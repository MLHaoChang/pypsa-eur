"""
Minimum hourly-matched carbon-free energy (CFE) share as LP rows (DC study
chain 24, owner decision DC-CHAIN-D6).

The target is the share `services.results.cfe_score` reports, per investment
period P:

    score_P = Σ_h min(load_h, clean_h) / Σ_h load_h  ≥  f

with h the local clock hours of P. The rows read every term from
`cfe_score.definition`, so the constraint and the reported score count the
same loads, the same clean generators, PPAs and grid share, the same weights
(`snapshot_weightings.objective`) and the same local hours.

The min is written exactly with one variable per hour, ``CfeShare-matched``:

    matched_h ≤ load_h,  matched_h ≤ clean_h                       (two rows per hour)
    Σ_{h∈P} matched_h ≥ f · Σ_{h∈P} load_h                         (``min_cfe_share[_P]``)

Any matched_h at or below min(load_h, clean_h) is feasible, so the last row
holds iff Σ_h min(load_h, clean_h) reaches f · load. matched_h has no lower
bound: with the export term below, clean_h can be negative in an hour that
exports more than its clean supply, and a bound at 0 would forbid that
export; free, such an hour lowers the sum instead.

Two terms of the score are not linear; each is written so that the LP's
clean_h is never MORE than the score's, so a feasible LP always reports a
score ≥ f (never less):

  * the score takes the PoC export from on-site generation pro rata
    (``export × clean / all on-site``, a product of two variables); the rows
    take the whole export from the clean on-site generation instead;
  * the score clips each flow at 0; the rows count export at
    ``CfeShare-export`` ≥ max(0, p) and import and generation unclipped (a
    negative import only lowers clean_h).

Without a PoC export the two are equal and a binding target reports exactly f.
With one the LP pays for each exported MWh in clean supply, where the score
charges only its clean share: a site that exports can meet the target at a
higher cost than the score alone would need (disclosed, not a parity break:
the reported score is never below f).

Off (None, 0, non-finite) leaves the LP untouched. A target with no
commercial config is refused (``CfeShareRefusal``, code
``min_cfe_share_needs_meter``): the score has no meter, so no site, without one.
Rolling and myopic solves are refused by validation
(`validation_service._check_min_cfe_share`), as the renewable fraction is.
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
MATCHED = "CfeShare-matched"
EXPORT = "CfeShare-export"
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
    """The configured share in [0, 1], or None when off (None, 0, non-finite)."""
    raw = getattr(cfg, "min_cfe_share", None)
    try:
        f = float(raw) if raw is not None else None
    except (TypeError, ValueError):
        return None
    if f is None or not math.isfinite(f) or f <= 0.0:
        return None
    return min(f, 1.0)


def _pct(f: float) -> str:
    return f"{f * 100:g}%"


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
    codes, uniques = pd.factorize(
        pd.MultiIndex.from_arrays([pd.Index(period, dtype=object), hour])
    )
    group_period = [u[0] for u in uniques]
    periods = list(dict.fromkeys(period))
    return codes, group_period, periods


def _load_mw(n, loads, sns) -> np.ndarray:
    """The site loads' set points per snapshot, as the LP reads them."""
    if not loads:
        return np.zeros(len(sns))
    ps = n.get_switchable_as_dense("Load", "p_set", sns)
    return ps[loads].sum(axis=1).to_numpy(dtype=float)


def _build(n, snapshots, f: float, cfg, log_queue) -> dict:
    import xarray as xr

    from services.results.cfe_score import definition

    m = n.model
    c = _commercial(cfg)
    d = definition(n, c)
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
            NEEDS_METER, f"{LABEL}: the LP has no dispatch to constrain."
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
            np.repeat(k[:, None], len(names), axis=1),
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
                lvar, d.import_links, np.nan_to_num(d.grid_cfe.to_numpy(dtype=float))
            ),
        )
    if d.export_link and lvar is not None and d.export_link in lnames:
        exp_v = lvar.sel(name=d.export_link)
        lo = n.get_switchable_as_dense("Link", "p_min_pu", sns)[d.export_link]
        if (lo < 0).any():
            z = m.add_variables(lower=0.0, coords=[snap_coord.to_index()], name=EXPORT)
            m.add_constraints(z - exp_v >= 0, name=f"{EXPORT}-def")
            exp_v = z
        clean = add(
            clean,
            exp_v * xr.DataArray(w, dims=["snapshot"], coords={"snapshot": snap_coord}),
            sign=-1.0,
        )
    clean_const = w * d.offsite_baseload_mw
    # Load per snapshot (MWh): the site loads' set points less DC curtailment.
    load_const = w * _load_mw(n, d.loads, sns)
    curt = weighted(gvar, list(d.curtailment.values()))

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
    if curt is not None:
        m.add_constraints(
            matched + curt.groupby(keys).sum() <= hour_load, name=f"{MATCHED}-load"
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
        if total <= 0:
            _safe_log(
                log_queue,
                f"{LABEL}: no site load"
                + ("" if P is None else f" in {P}")
                + ", so no row is written.",
            )
            continue
        lhs = matched.sel(cfe_hour=hours[in_p]).sum()
        if curt is not None:
            snap_in = np.isin(codes, np.flatnonzero(in_p))
            mask = xr.DataArray(
                snap_in.astype(float),
                dims=["snapshot"],
                coords={"snapshot": snap_coord},
            )
            lhs = lhs + f * (curt * mask).sum()
        m.add_constraints(lhs >= f * total, name=row_name(P))
    return {"target": f, "demand": demand}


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


def infeasibility_lines(n, cfg) -> list[str]:
    """The hints of an infeasible solve with the target on: the row per
    period, the target and the matched energy it needs. Empty when off."""
    f = target_of(cfg)
    if f is None:
        return []
    built = getattr(n, _BUILT, None) or {}
    if built.get("target") != f:
        return [
            f"{LABEL}: the target of {_pct(f)} hourly-matched carbon-free energy "
            f"(row {ROW}) could not be met. Lower the target, or add carbon-free "
            "supply that runs in the hours the site uses it."
        ]
    lines = []
    for P, demand in built.get("demand", {}).items():
        if demand <= 0:
            continue
        where = "" if P is None else f" in {P}"
        lines.append(
            f"{LABEL}: the target of {_pct(f)}{where} hourly-matched carbon-free energy "
            f"(row {row_name(P)}) needs {f * demand:,.1f} MWh of the site's "
            f"{demand:,.1f} MWh met by carbon-free supply in the same hour. Lower the "
            "target, or add carbon-free supply (on-site, a clean PPA or a cleaner grid "
            "share) that runs in the hours the site uses it."
        )
    return lines
