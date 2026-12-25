"""
Minimum hourly-matched carbon-free energy (CFE) share as LP rows (DC study
chain 24, owner decision DC-CHAIN-D6).

The target is the share `services.results.cfe_score` reports, per investment
period P:

    score_P = (Σ_h min(load_h, clean_h) − R) / (Σ_h load_h − R)  ≥  f

with h the local clock hours of P, load_h the electric loads plus what the
converters draw (a variable of the LP), and R the electricity that came back
through a fuel cell (`services.results.cfe_converters`). The rows read every term from
`cfe_score.definition`, so the constraint and the reported score count the
same loads, the same clean generators, PPAs and grid share, the same weights
(`snapshot_weightings.objective`) and the same local hours.

The min is written exactly with one variable per hour, ``CfeShare-matched``:

    matched_h ≤ load_h,  matched_h ≤ clean_h                       (two rows per hour)
    Σ_{h∈P} matched_h − R ≥ f · (Σ_{h∈P} load_h − R)               (``min_cfe_share[_P]``)

Any matched_h at or below min(load_h, clean_h) is feasible, so the last row
holds iff Σ_h min(load_h, clean_h) reaches f · load. matched_h has no lower
bound: with the export term below, clean_h can be negative in an hour that
exports more than its clean supply, and a bound at 0 would forbid that
export; free, such an hour lowers the sum instead.

A converter that runs both ways (``p_min_pu`` < 0) draws and gives back through
one variable, which no row can tell apart: the target is refused
(``CONVERTER_REVERSIBLE``). The score caps R at what the converters drew and a
share at 0; the rows do not, which only asks more of the LP.

Two terms of the score are not linear; each is written so that the LP's
clean_h is never MORE than the score's, so a feasible LP always reports a
score ≥ f (never less):

  * the score takes the PoC export from on-site generation pro rata
    (``export × clean / all on-site``, a product of two variables); the rows
    take the whole export from the clean on-site generation instead;
  * the score clips each flow at 0; the rows count import and generation
    unclipped (a negative import only lowers clean_h). The export is one-way
    (the commercial bindings refuse a reversible export link), so its p is
    already the score's clipped export.

Without a PoC export the two are equal and a binding target reports exactly f.
With one the LP pays for each exported MWh in clean supply, where the score
charges only its clean share: a site that exports can meet the target at a
higher cost than the score alone would need (disclosed, not a parity break:
the reported score is never below f).

Off (None, 0, non-finite) leaves the LP untouched. A target with no
commercial config is refused (``CfeShareRefusal``, code
``min_cfe_share_needs_meter``): the score has no meter, so no site, without one.
Rolling and myopic solves are refused by validation
(`validation_service._check_min_cfe_share`), as the renewable fraction is,
and the sizing loop refuses the target (`sizing_loop_runner.refusals`): its
inner rounds solve a reduced year, and a share met there is not the project's.
LP slack generators (lost load, DC curtailment) are no clean supply
(`cfe_score.definition`).
"""

from __future__ import annotations

import logging
import math
from typing import Any

import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)

ROW = "min_cfe_share"
LABEL = "Carbon-free energy target"
NEEDS_METER = "min_cfe_share_needs_meter"
NO_DISPATCH = "min_cfe_share_no_dispatch"
LOAD_UNKNOWN = "min_cfe_share_load_not_established"
INVALID = "min_cfe_share_invalid"
CONVERTER_REVERSIBLE = "min_cfe_share_converter_reversible"
CONVERTER_PATHS = "min_cfe_share_converter_paths"
MATCHED = "CfeShare-matched"
# The facts the rows were built from, kept on the network while they exist.
_BUILT = "_min_cfe_share_rows"


class CfeShareRefusal(ValueError):
    """The target cannot be written on this network; ``code`` names why."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def row_name(period: Any) -> str:
    """The share row of one investment period (None: the single-period row)."""
    return ROW if period is None else f"{ROW}_{period}"


def target_of(cfg: Any) -> float | None:
    """The configured share in (0, 1], or None when off (None, 0, non-finite,
    as the renewable fraction reads them). A share above 1 or below 0 raises
    ``CfeShareRefusal(INVALID)``: the schema refuses it, so only a hand-made
    config carries one, and it is never silently clamped to 100 %."""
    raw = getattr(cfg, "min_cfe_share", None)
    try:
        f = float(raw) if raw is not None else None
    except (TypeError, ValueError):
        return None
    if f is None or not math.isfinite(f) or f == 0.0:
        return None
    if f < 0.0 or f > 1.0:
        raise CfeShareRefusal(
            INVALID,
            f"{LABEL}: {raw} is not a share from 0 to 1 (0 % to 100 %).",
        )
    return f


def converters_reach(n, cfg) -> bool:
    """Solve rule `clean_energy_converter`: the target is on, and the site has
    a converter or a load that is not electricity, so its rows changed."""
    from services.results.cfe_score import definition

    if target_of(cfg) is None or not getattr(cfg, "commercial", None):
        return False
    d = definition(n, _commercial(cfg))
    return bool(d.converters.electric or d.left_out)


def boundary_moved(n, cfg) -> bool:
    """Solve rule `site_boundary`: the target is on, and the rows counted what stands behind a branch that is not in
    service, or a load that is switched off (E1-55)."""
    from services.adequacy.demand import loads_off
    from services.commercial import lp_bindings as _lp

    if target_of(cfg) is None or not getattr(cfg, "commercial", None):
        return False
    c = _commercial(cfg)
    site = _lp._meter_sides(n, c, idle=True)[0]
    return _lp.boundary_moved(n, c) or any(
        str(n.loads.at[load, "bus"]) in site for load in loads_off(n)
    )


def _pct(f: float) -> str:
    return f"{f * 100:g} %"  # the app's percent spacing


def _mwh(x: float, figures: int = 4) -> str:
    """``x`` MWh in ``figures`` significant figures with thousands separators,
    no exponent and no trailing ".0" (UX 39): 2,400, 80, 0.5, 12,350,000. A
    value that is not finite prints as Python prints it."""
    if not math.isfinite(x):
        return f"{x}"
    v = float(f"{x:.{figures}g}")
    if v == 0:
        return "0"
    decimals = max(0, figures - 1 - math.floor(math.log10(abs(v))))
    text = f"{v:,.{decimals}f}"
    return text.rstrip("0").rstrip(".") if "." in text else text


def _figures_apart(a: float, b: float) -> int:
    """How many significant figures `_mwh` needs so ``a`` and ``b`` print
    apart: four, or more where four would print two different values alike
    (GK A: a need of 12,349 against a reach of 12,346 never reads "12,350"
    twice), as ``ssti_apart`` does."""
    figures = 4
    while _mwh(a, figures) == _mwh(b, figures) and a != b and figures < 17:
        figures += 1
    return figures


# A shortfall at or below this share of the need is inside the solver's
# feasibility tolerance: the hint does not call it short (GK A).
_SHORT_TOL = 1e-6


def _safe_log(log_queue, msg: str) -> None:
    if log_queue is None:
        return
    try:
        log_queue.put(msg)
    except Exception:  # noqa: BLE001
        pass


def _commercial(cfg):
    from services.commercial import lp_bindings as _lp

    commercial = getattr(cfg, "commercial", None)
    if not commercial:
        raise CfeShareRefusal(
            NEEDS_METER,
            f"{LABEL}: the target of {_pct(target_of(cfg) or 0.0)} hourly-matched "
            "carbon-free energy needs the site's meter (a commercial setup with the PoC "
            "link): without it there is no site load to match. Set up the commercial "
            "meter, or unset the target.",
        )
    return _lp._parse(commercial)


def _groups(sns, timezone) -> tuple[np.ndarray, list, list]:
    """(the hour group of each snapshot, each group's period, the periods)."""
    from services.results.cfe_score import hour_keys

    hour = hour_keys(sns, timezone)
    multi = isinstance(sns, pd.MultiIndex)
    period = list(sns.get_level_values(0)) if multi else [None] * len(sns)
    codes, _ = pd.factorize(
        pd.MultiIndex.from_arrays([pd.Index(period, dtype=object), hour])
    )
    # Each group's period from its first snapshot (factorize reads None as NaN).
    first = np.unique(codes, return_index=True)[1]
    group_period = [period[i] for i in first]
    periods = list(dict.fromkeys(period))
    return codes, group_period, periods


def _load_mw(n, d, sns) -> np.ndarray:
    """The site loads' set points per snapshot, as the LP reads them, in the periods they are behind the meter."""
    loads = d.loads
    if not loads:
        return np.zeros(len(sns))
    ps = n.get_switchable_as_dense("Load", "p_set", sns)
    # A NaN stays NaN (pandas' sum would skip it): the caller refuses it.
    return sum(
        np.where(_at(n, d, l, sns), ps[l].to_numpy(dtype=float), 0.0) for l in loads
    )


def _at(n, d, name, sns):
    """`Definition.at` on the snapshots ``sns`` of the solve."""
    there = d.at(name)
    return there if there is True else there[n.snapshots.get_indexer(sns)]


def _build(n, snapshots, f: float, cfg, log_queue) -> dict:
    import xarray as xr

    from services.results.cfe_converters import drawn, returned
    from services.results.cfe_score import _names, definition

    m = n.model
    c = _commercial(cfg)
    d = definition(n, c)
    conv = d.converters
    if conv.unfollowed:
        raise CfeShareRefusal(
            CONVERTER_PATHS,
            f"{LABEL}: the target of {_pct(f)} cannot be written: {_names(conv.unfollowed)} join "
            "too many buses in too many ways to follow what the site's electricity made. Join "
            "the buses with fewer links, or unset the target.",
        )
    if conv.reversible:
        one = len(conv.reversible) == 1
        raise CfeShareRefusal(
            CONVERTER_REVERSIBLE,
            f"{LABEL}: the target of {_pct(f)} cannot be written while {_names(conv.reversible)} "
            + (
                "runs both ways: what it draws and what it gives back cannot be told apart. "
                "Model it as two links, or unset the target."
                if one
                else "run both ways: what they draw and what they give back cannot be told apart. "
                "Model each as two links, or unset the target."
            ),
        )
    sns = snapshots
    w = n.snapshot_weightings.objective.reindex(sns).to_numpy(dtype=float)
    codes, group_period, periods = _groups(sns, c.timezone)
    gvar = m.variables["Generator-p"] if "Generator-p" in m.variables else None
    lvar = m.variables["Link-p"] if "Link-p" in m.variables else None
    gnames = set(gvar.indexes["name"]) if gvar is not None else set()
    lnames = set(lvar.indexes["name"]) if lvar is not None else set()
    snap_coord = (
        (gvar if gvar is not None else lvar).coords["snapshot"]
        if (gvar is not None or lvar is not None)
        else None
    )
    if snap_coord is None:
        raise CfeShareRefusal(
            NO_DISPATCH, f"{LABEL}: the LP has no dispatch to constrain."
        )
    if d.grid_cfe is None and d.import_links:
        _safe_log(
            log_queue,
            f"{LABEL}: no grid carbon-free share is bound, so grid "
            "import counts as 0% carbon-free (as the reported score does).",
        )

    def weighted(var, names, coef_t: np.ndarray | None = None):
        """Σ_name w_t·coef_t·var[t, name] per snapshot, or None."""
        names = [x for x in names if x in (gnames if var is gvar else lnames)]
        if var is None or not names:
            return None
        k = w if coef_t is None else w * coef_t
        da = xr.DataArray(
            np.column_stack([np.where(_at(n, d, x, sns), k, 0.0) for x in names]),
            dims=["snapshot", "name"],
            coords={"snapshot": snap_coord, "name": names},
        )
        return (var.sel(name=names) * da).sum("name")

    def add(a, b, sign=1.0):
        if b is None:
            return a
        b = b if sign > 0 else -b
        return b if a is None else a + b

    # Clean supply per snapshot (MWh): on-site clean, minus the export, plus
    # off-site PPAs and grid import × its carbon-free share.
    clean = weighted(gvar, d.onsite_clean)
    clean = add(clean, weighted(gvar, d.offsite_assets))
    if d.grid_cfe is not None:
        clean = add(
            clean,
            weighted(
                lvar,
                d.import_links,
                np.nan_to_num(d.grid_cfe.reindex(sns).to_numpy(dtype=float)),
            ),
        )
    if d.export_link and lvar is not None and d.export_link in lnames:
        # The export runs one way: the commercial bindings refuse a reversible
        # export link (`commercial.binding_invalid`), so p ≥ 0 is the score's
        # clipped export.
        exp_v = lvar.sel(name=d.export_link)
        clean = add(
            clean,
            exp_v * xr.DataArray(w, dims=["snapshot"], coords={"snapshot": snap_coord}),
            sign=-1.0,
        )
    clean_const = w * d.offsite_baseload_mw
    # Load per snapshot (MWh): the site loads' set points less DC curtailment.
    load_mw = _load_mw(n, d, sns)
    if np.isnan(load_mw).any():
        # The score reads such a load as not established (None), never as 0.
        raise CfeShareRefusal(
            LOAD_UNKNOWN,
            f"{LABEL}: the target of {_pct(f)} cannot be written: a site load's p_set "
            "is not a number in some snapshots, so the load to match is unknown.",
        )
    load_const = w * load_mw
    curt = weighted(gvar, list(d.curtailment.values()))

    def flows(coef: dict):
        """Σ_link w_t·coef_t·p[t, link] per snapshot, or None."""
        names = [k for k, v in coef.items() if k in lnames and v.any()]
        if not names:
            return None
        da = xr.DataArray(
            np.column_stack([w * coef[k] for k in names]),
            dims=["snapshot", "name"],
            coords={"snapshot": snap_coord, "name": names},
        )
        return (lvar.sel(name=names) * da).sum("name")

    unknown = [
        k for k, v in {**conv.electric, **conv.returned}.items() if np.isnan(v).any()
    ]
    if unknown:
        raise CfeShareRefusal(
            LOAD_UNKNOWN,
            f"{LABEL}: the target of {_pct(f)} cannot be written: an efficiency of "
            f"{_names(unknown)} is not a number in some snapshots, so what "
            f"{'it draws' if len(unknown) == 1 else 'they draw'} is unknown.",
        )
    one = np.ones(len(sns))
    at = n.snapshots.get_indexer(sns)
    draw = flows({k: drawn(one, e[at]) for k, e in conv.electric.items()})
    back = flows(
        {
            k: returned(one, conv.electric[k][at], r[at])
            for k, r in conv.returned.items()
        }
    )

    keys = xr.DataArray(
        codes, dims=["snapshot"], coords={"snapshot": snap_coord}, name="cfe_hour"
    )
    hours = pd.RangeIndex(len(group_period), name="cfe_hour")
    # Free below: an hour whose export exceeds its clean supply has a
    # negative clean_h here, and a bound at 0 would forbid that export
    # outright; free, the hour only lowers the sum (the conservative side).
    matched = m.add_variables(lower=-np.inf, coords=[hours], name=MATCHED)
    load_h = np.bincount(codes, weights=load_const, minlength=len(hours))
    base_h = np.bincount(codes, weights=clean_const, minlength=len(hours))
    hour_load = xr.DataArray(load_h, coords=[hours])
    # What the hour's load takes from ``matched`` beyond the set points.
    less = add(curt, draw, sign=-1.0)
    if less is not None:
        m.add_constraints(
            matched + less.groupby(keys).sum() <= hour_load, name=f"{MATCHED}-load"
        )
    else:
        m.add_constraints(matched <= hour_load, name=f"{MATCHED}-load")
    hour_base = xr.DataArray(base_h, coords=[hours])
    if clean is not None:
        m.add_constraints(
            matched - clean.groupby(keys).sum() <= hour_base, name=f"{MATCHED}-clean"
        )
    else:
        m.add_constraints(matched <= hour_base, name=f"{MATCHED}-clean")

    gp = np.asarray(group_period, dtype=object)
    demand: dict = {}
    for P in periods:
        in_p = (
            np.array([g == P for g in gp]) if P is not None else np.ones(len(gp), bool)
        )
        total = float(load_h[in_p].sum())
        demand[P] = total
        if total <= 0 and draw is None:
            _safe_log(
                log_queue,
                f"{LABEL}: no site load"
                + ("" if P is None else f" in {P}")
                + ", so no row is written.",
            )
            continue
        lhs = matched.sel(cfe_hour=hours[in_p]).sum()
        if less is not None or back is not None:
            snap_in = np.isin(codes, np.flatnonzero(in_p))
            mask = xr.DataArray(
                snap_in.astype(float),
                dims=["snapshot"],
                coords={"snapshot": snap_coord},
            )
            if less is not None:
                lhs = lhs + f * (less * mask).sum()
            if back is not None:
                lhs = lhs - (1.0 - f) * (back * mask).sum()
        m.add_constraints(lhs >= f * total, name=row_name(P))
    return {
        "target": f,
        "demand": demand,
        "draws": [k for k, e in conv.electric.items() if (e > 0).any()],
    }


def wrap_lp(network, user_fn, cfg, log_queue=None):
    """Compose extra_functionality with the CFE share rows. Off returns
    ``user_fn`` unchanged, so the LP is untouched."""
    f = target_of(cfg)
    try:
        setattr(network, _BUILT, None)  # never another solve's facts
    except Exception:  # noqa: BLE001
        pass
    if f is None:
        return user_fn
    _commercial(cfg)  # refuse before the LP is built

    def wrapper(n, snapshots):
        if user_fn is not None:
            user_fn(n, snapshots)
        setattr(n, _BUILT, _build(n, snapshots, f, cfg, log_queue))

    return wrapper


def max_matched_mwh(n, cfg) -> dict:
    """Per period, the most the plan's carbon-free supply could match:
    Σ_h min(load_h, the most clean energy the hour could see), the clean
    generators and PPA assets at p_nom_max (extendable) or p_nom, times
    p_max_pu, plus baseload PPAs and the import links at capacity times the
    grid's carbon-free share. ∞ when an extendable clean asset has no cap
    and the hour has load."""
    from services.adequacy.energization import capped_mw
    from services.results.cfe_score import definition

    c = _commercial(cfg)
    d = definition(n, c)
    sns = n.snapshots
    w = n.snapshot_weightings.objective.reindex(sns).to_numpy(dtype=float)
    codes, group_period, periods = _groups(sns, c.timezone)

    def cap_mw(component, names) -> np.ndarray:
        out = np.zeros(len(sns))
        df = n.static(component)
        pmax = n.get_switchable_as_dense(component, "p_max_pu", sns)
        for x in names:
            if x not in df.index or not bool(df.at[x, "active"]):
                continue
            ext = bool(df.at[x, "p_nom_extendable"])
            cap = float(df.at[x, "p_nom_max"] if ext else df.at[x, "p_nom"])
            pu = pmax[x].clip(lower=0.0).to_numpy(dtype=float)

            mw = np.where((pu > 0) & d.at(x), pu * cap, 0.0)
            out = out + (
                capped_mw(n, x, mw) if component == "Link" else mw
            )  # within the connection schedule
        return out

    clean = (
        cap_mw("Generator", d.onsite_clean + d.offsite_assets) + d.offsite_baseload_mw
    )
    if d.grid_cfe is not None:
        share = np.nan_to_num(d.grid_cfe.to_numpy(dtype=float))
        clean = clean + np.where(share > 0, cap_mw("Link", d.import_links) * share, 0.0)
    clean_h = np.bincount(codes, weights=w * clean, minlength=len(group_period))
    load_h = np.bincount(
        codes, weights=w * _load_mw(n, d, sns), minlength=len(group_period)
    )
    per_h = np.minimum(load_h, clean_h)
    gp = list(group_period)
    return {P: float(sum(v for v, g in zip(per_h, gp) if g == P)) for P in periods}


def infeasibility_lines(n, cfg) -> list[str]:
    """The hints of an infeasible solve with the target on: the row per
    period, the target and the matched energy it needs, and the most the
    clean supply could match. Empty when off. The site load it names is the
    loads' set point, before any DC curtailment the solve could have made
    (the LP's row takes curtailment off; the hint cannot know how much)."""
    f = target_of(cfg)
    if f is None:
        return []
    built = getattr(n, _BUILT, None) or {}
    if built.get("target") != f:
        return [
            f"{LABEL}: {_pct(f)} hourly-matched carbon-free energy "
            f"(row {ROW}) could not be met. Lower the target, or add carbon-free "
            "supply that runs in the hours the site uses it."
        ]
    if built.get("draws"):
        from services.results.cfe_score import _names

        draws = built["draws"]
        # What these draw is the plan's to choose, so neither the need nor the
        # reach is a number before the solve.
        return [
            f"{LABEL}: {_pct(f)}{'' if P is None else f' in {P}'} hourly-matched carbon-free "
            f"energy (row {row_name(P)}) could not be met for the site's {_mwh(demand)} MWh of "
            f"load and what {_names(draws)} {'draws' if len(draws) == 1 else 'draw'}. Lower the target, or add "
            "carbon-free supply that runs in the hours the site uses it."
            for P, demand in built.get("demand", {}).items()
        ]
    try:
        reach = max_matched_mwh(n, cfg)
    except Exception:  # noqa: BLE001 — the hint goes without the reach
        reach = {}
    lines = []
    for P, demand in built.get("demand", {}).items():
        if demand <= 0:
            continue
        where = "" if P is None else f" in {P}"
        need = f * demand
        can = reach.get(P)
        figures = 4
        if can is None:
            most = ""
        elif math.isinf(can):
            most = " Carbon-free supply can match an unbounded amount."
        else:
            short = max(need - can, 0.0)
            short = short if short > _SHORT_TOL * need else 0.0
            figures = _figures_apart(need, can) if short else 4
            most = f" Carbon-free supply can match at most {_mwh(can, figures)} MWh" + (
                f", so it is {_mwh(short)} MWh short." if short else "."
            )
        # UX 39: short sentences, cause first; the card keeps all but the advice.
        lines.append(
            f"{LABEL}: {_pct(f)}{where} hourly-matched carbon-free energy "
            f"(row {row_name(P)}) needs {_mwh(need, figures)} MWh of the site's "
            f"{_mwh(demand, figures)} MWh met by carbon-free supply in the same hour.{most} "
            "Lower the target, or add carbon-free supply (on-site, a clean PPA or a "
            "cleaner grid share) that runs in the hours the site uses it."
        )
    return lines
