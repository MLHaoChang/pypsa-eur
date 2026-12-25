"""
One demand basis for every adequacy engine (Phase 12c-0; the fifteenth
finding).

``load_scalers`` / ``load_scalers_by_carrier`` scale the loads
transiently inside ``_apply_modelling_assumptions`` — before
the LP, reverted after — so the LP, the ENS cap and the reserve-margin
CONSTRAINT see scaled demand while every engine that reads the restored
network (``snapshot_inputs``, ``fleet_and_residual``, the route-side
``reserve_margin_facts``, both certifying loops) saw the raw series. On a
project with a 1.25 growth factor the coupling loop certified a plan built for
125 % of demand against 100 % of it.

This module owns the ONE factor resolution. ``_apply_modelling_assumptions``
puts the scaled copy of ``lp_demand_frame`` in place for the LP; everything else
reads that function; ``lp_scaled_load_frame`` (the Results/Compare tabs) takes
its fallback from here too. Three consumers, one rule — the rule is the LP's,
verbatim (plan 12c v3.1 A1):

* gated on ``cfg.multi_investment_periods`` and a MultiIndex snapshot axis —
  exactly the LP's gate;
* a load with a profile, and a load typed as one number (E1-08): the scaled
  frame gets a column for it, the number times each period's factor. Every
  reader takes a load's column before its static ``loads.p_set``, the LP
  included, so all of them see the same demand;
* per-carrier first, legacy global second, identity third; non-finite or
  unparseable factors are identity; the carrier fallback is ``"unspecified"``.
"""
from __future__ import annotations

import math

import numpy as np
import pandas as pd


def _constant_loads(n, p_set) -> list[str]:
    """The loads typed as one number other than 0, with no profile."""
    loads = getattr(n, "loads", None)
    if loads is None or "p_set" not in loads.columns:
        return []
    typed = pd.to_numeric(loads["p_set"], errors="coerce")
    return [
        name for name, mw in typed.items()
        if name not in p_set.columns and math.isfinite(mw) and mw != 0.0
    ]


def has_constant_loads(n) -> bool:
    """Whether a growth factor could scale a load typed as one number."""
    p_set = getattr(getattr(n, "loads_t", None), "p_set", None)
    return (
        p_set is not None
        and isinstance(n.snapshots, pd.MultiIndex)
        and bool(_constant_loads(n, p_set))
    )


def scaled_constant_loads(n, cfg) -> list[str]:
    """The loads typed as one number that a factor scales. A solve from before
    E1-08 left them unscaled, so the input fingerprint marks such a network."""
    scaled = {name for _period, name, *_ in load_scale_factors(n, cfg)}
    return sorted(str(name) for name in scaled & set(_constant_loads(n, n.loads_t.p_set))) if scaled else []


def loads_in_service(n) -> pd.Index:
    """The Loads PyPSA counts in the balance: every one whose ``active`` is
    not False. A load that is off draws nothing, but its ``p_set`` stays and a
    solve still writes its ``loads_t.p``, so whoever adds up load takes the
    names from here. PyPSA's Load has no build year and no lifetime, so the
    answer is the same in every period (a network that adds those columns to
    its loads itself is read by ``active`` alone, as before)."""
    loads = getattr(n, "loads", None)
    if loads is None:
        return pd.Index([])
    if "active" not in loads.columns:
        return loads.index
    from services.adequacy.activity import active_mask

    return loads.index[active_mask(n, "loads", "ALL").reindex(loads.index).to_numpy(bool)]


def loads_off(n) -> list[str]:
    """The Loads that are switched off (``loads_in_service``), in the network's
    order, for the notes that name them."""
    loads = getattr(n, "loads", None)
    if loads is None:
        return []
    on = loads_in_service(n)
    return [str(x) for x in loads.index if x not in on]


class NoLoadInService(ValueError):
    """Every load the study would look at is switched off, so there is nothing
    to be short of: a result of 0 h would read as "covered"."""


def off_words(names) -> str:
    return ", ".join(f"“{x}”" for x in names[:5]) + (f" and {len(names) - 5} more" if len(names) > 5 else "")


def loads_off_note(names) -> str:
    """The one sentence every result with hours or a verdict carries."""
    return f"switched-off loads are not counted: {off_words(names)}"


def with_loads_off(warning: str | None, names) -> str | None:
    """A study's standing warning, with ``loads_off_note`` when a load is off.
    The panels show the warning as the server words it."""
    if not names:
        return warning
    note = loads_off_note(names)
    return f"{warning + ' ' if warning else ''}{note[0].upper()}{note[1:]}."


def refuse_no_load(n, names=None, what: str = "load") -> None:
    """Raise ``NoLoadInService`` when there are loads (``names``, or those the
    engines count: every one on an electrical bus, whatever its own carrier,
    as ``copt.fleet_and_residual`` adds them up) and every one is switched off."""
    from services.adequacy.metrics import electrical_columns

    if names is None:
        loads = getattr(n, "loads", None)
        if loads is None or "bus" not in loads.columns:
            return
        buses = set(electrical_columns(n, list(n.buses.index)))
        names = [i for i, b in loads["bus"].items() if str(b) in buses]
    off = set(loads_off(n))
    names = [str(x) for x in names]
    if names and all(x in off for x in names):
        raise NoLoadInService(
            f"not evaluated: every {what} is switched off ({off_words(names)}). "
            "Switch one on to run this study.")


def load_scale_factors(n, cfg) -> list[tuple]:
    """``[(period, load, carrier_key, factor), ...]`` for every
    (period, load) whose resolved factor is not 1.0 — the LP's
    resolution, nothing else. Empty when the LP would scale nothing."""
    if cfg is None:
        return []
    # Saved settings open unchecked, and the solve's fingerprint reads them: a block that is no mapping scales nothing.
    by_carrier_cfg, load_scalers = (
        block if isinstance(block := getattr(cfg, key, None), dict) else {}
        for key in ("load_scalers_by_carrier", "load_scalers")
    )
    loads_t = getattr(n, "loads_t", None)
    p_set = getattr(loads_t, "p_set", None) if loads_t is not None else None
    if not (
        getattr(cfg, "multi_investment_periods", False)
        and (load_scalers or by_carrier_cfg)
        and isinstance(getattr(n, "snapshots", None), pd.MultiIndex)
        and p_set is not None
    ):
        return []
    names = [*p_set.columns, *_constant_loads(n, p_set)]
    from services.solver_service import _canonical_load_carrier_key

    loads = getattr(n, "loads", None)
    carrier_by_col: dict[str, str] = {}
    if loads is not None and "carrier" in loads.columns:
        for col in names:
            if col in loads.index:
                carrier_by_col[col] = _canonical_load_carrier_key(loads.at[col, "carrier"])
            else:
                carrier_by_col[col] = "unspecified"
    else:
        for col in names:
            carrier_by_col[col] = "unspecified"

    def _finite(raw):
        try:
            f = float(raw)
        except (TypeError, ValueError, OverflowError):
            return None
        return f if math.isfinite(f) else None

    out: list[tuple] = []
    for period in sorted(set(n.snapshots.get_level_values(0))):
        for col in names:
            carrier_key = carrier_by_col.get(col, "unspecified")
            factor = None
            car_block = by_carrier_cfg.get(carrier_key)
            if isinstance(car_block, dict):
                raw = car_block.get(str(period))
                if raw is not None:
                    factor = _finite(raw)
            if factor is None and load_scalers:
                raw = load_scalers.get(str(period))
                if raw is not None:
                    factor = _finite(raw)
            if factor is None or factor == 1.0:
                continue
            out.append((period, col, carrier_key, factor))
    return out


def lp_demand_frame(n, cfg):
    """``loads_t.p_set`` as the LP sees it, with a column for each constant load a
    factor scales. Returns the frame ITSELF (no
    copy) when nothing is scaled, so the no-scaler path is bit-identical to
    reading the frame directly; a scaled copy otherwise. ``None`` when the
    network has no ``loads_t``.

    The returned frame MAY BE THE LIVE MODEL INPUT — read it, never mutate
    it (12c-0 shipped-code review, finding 2: every consumer today is
    read-only; a future in-place op would corrupt ``loads_t.p_set``)."""
    loads_t = getattr(n, "loads_t", None)
    p_set = getattr(loads_t, "p_set", None) if loads_t is not None else None
    if p_set is None:
        return None
    factors = load_scale_factors(n, cfg)
    if not factors:
        return p_set
    df = p_set.reindex(n.snapshots) if p_set.empty else p_set.copy(deep=True)
    constant = list(dict.fromkeys(col for _p, col, *_ in factors if col not in df.columns))
    df[constant] = n.loads.loc[constant, "p_set"].to_numpy(dtype=float)
    period_level = df.index.get_level_values(0)
    masks = {period: period_level == period for period, *_ in factors}
    for period, col, _carrier, factor in factors:
        df.loc[masks[period], col] = df.loc[masks[period], col] * factor
    return df


def with_constant_loads(n, frame):
    """``lp_demand_frame`` with a column for every load typed as one number, scaled or not:
    a reader that adds up the frame then misses none. An empty frame comes back as it is."""
    if frame is None or frame.empty:
        return frame
    names = _constant_loads(n, frame)
    if not names:
        return frame
    out = frame.copy()
    out[names] = n.loads.loc[names, "p_set"].to_numpy(dtype=float)
    return out


def solved_demand(n, loads=None):
    """MW per snapshot of each load as the solve took it: ``loads_t.p``, PyPSA's record of the
    scaled demand, else (no solve) the typed ``p_set``; 0 for a load that is switched off. For readers after the solve without its
    config; unserved energy is a Generator's, never taken off here."""
    demand = n.get_switchable_as_dense("Load", "p_set")
    solved = n.loads_t.p.reindex(index=n.snapshots, columns=demand.columns)
    demand = solved.where(solved.notna(), demand)
    if "active" in n.loads.columns:    # PyPSA records a switched-off load's p_set, which nothing serves
        demand = demand.mul(n.loads["active"].reindex(demand.columns).astype(bool).astype(float), axis=1)
    return demand if loads is None else demand[loads]


def demand_frame_for(n, cfg, *, demand_scaled_in_place: bool):
    """The frame an engine reads: the raw ``loads_t.p_set`` when the caller
    says the LP's transforms are already applied in place (the solve
    wrapper), else the LP basis via ``lp_demand_frame``. The switch is
    explicit because ``_apply_modelling_assumptions`` scales the frame the
    engines read, and applying the factors twice is not idempotent
    (measured: ×1.25² — v3 review, finding 6)."""
    if demand_scaled_in_place:
        loads_t = getattr(n, "loads_t", None)
        return getattr(loads_t, "p_set", None) if loads_t is not None else None
    return lp_demand_frame(n, cfg)


def load_by_bus(n, cfg, *, demand_scaled_in_place: bool = False, only=None) -> dict:
    """``{bus: MW per snapshot}`` of the loads in service, on the demand basis
    of ``demand_frame_for``; a bus without one is left out. ``only``: of these
    loads."""
    frame = demand_frame_for(n, cfg, demand_scaled_in_place=demand_scaled_in_place)
    columns = getattr(frame, "columns", [])
    out: dict[str, np.ndarray] = {}
    for x in loads_in_service(n):
        if only is not None and x not in only:
            continue
        if x in columns:
            mw = frame[x].reindex(n.snapshots).fillna(0.0).to_numpy(float)
        else:
            mw = np.full(len(n.snapshots), _p_set(n.loads, x))
        bus = str(n.loads.at[x, "bus"])
        out[bus] = out[bus] + mw if bus in out else mw
    return out


def _p_set(loads, x) -> float:
    v = float(loads.at[x, "p_set"]) if "p_set" in loads.columns else 0.0
    return v if np.isfinite(v) else 0.0
