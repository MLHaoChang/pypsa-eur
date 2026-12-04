"""Battery roles (DC study chain 04): which constraints a battery takes.

A StorageUnit's ``eh_bess_role`` (``models.energy_hub.EH_BESS_ROLES``) says what the battery is for:

- ``load_side``: it smooths the load and rides through outages. Its headroom is committed to that, so it holds
  no operating reserve, and it does not shift energy between hours: an hourly LP cannot see the sub-hourly
  smoothing, so the unit's net hourly exchange follows the smoothing schedule, one row per snapshot,
  ``p_dispatch(t) − p_store(t) = s(t)`` (row ``ROW``). ``s`` is the series ``storage_units_t["eh_smoothing_mw"]``
  when the smoothing controller (issue 07) has written one for the unit, else 0: the unit holds its energy.
- ``generation_side``: it shifts energy and holds reserve (`operating_reserve`), with no extra row.
- ``both``: reserve and shifting, and it may follow the smoothing schedule as well; no extra row, since the
  shifting it is allowed is the freedom the schedule row takes away.
- unset (``""``, or no column): reserve and shifting, which is what every battery did before roles existed, so a
  network without the column solves as before. On the DC template an unset battery is a readiness gap
  (`services.adequacy.eh_readiness`).

Store-and-Link batteries (`split_storage`) carry the role onto the Store when migrated; the reserve does not count
them (see `operating_reserve`), and they take no schedule row here.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pandas as pd

from models.energy_hub import EH_BESS_ROLES
from services.solver.runtime import _safe_log

if TYPE_CHECKING:
    import pypsa

COLUMN = "eh_bess_role"
#: Optional per-unit hourly net exchange (MW, discharge positive) the smoothing controller writes.
SCHEDULE = "eh_smoothing_mw"
ROW = "bess_role_schedule"

SMOOTHING, RESERVE, SHIFTING = "smoothing", "reserve", "shifting"
_SETS: dict[str, frozenset[str]] = {
    "": frozenset({RESERVE, SHIFTING}),
    "load_side": frozenset({SMOOTHING}),
    "generation_side": frozenset({RESERVE, SHIFTING}),
    "both": frozenset({SMOOTHING, RESERVE, SHIFTING}),
}


def role_of(frame: pd.DataFrame, name: str) -> str:
    """The stored role of ``name`` in ``frame`` ("" when unset or the column is absent); ValueError when unknown."""
    if COLUMN not in frame.columns:
        return ""
    v = frame.at[name, COLUMN]
    v = "" if v is None or (isinstance(v, float) and pd.isna(v)) else str(v).strip()
    if v not in _SETS:
        raise ValueError(f"{name}: {v!r} is not a battery role; expected one of {[r for r in EH_BESS_ROLES if r]}")
    return v


def constraint_sets(role: str) -> frozenset[str]:
    """The constraint sets a role takes: a subset of {smoothing, reserve, shifting}."""
    return _SETS[role]


def takes(n: "pypsa.Network", name: str, what: str) -> bool:
    """Whether StorageUnit ``name`` takes constraint set ``what``."""
    return what in constraint_sets(role_of(n.storage_units, name))


def scheduled(n: "pypsa.Network") -> list[str]:
    """The StorageUnits that get the schedule row: smoothing without shifting (load-side only)."""
    su = n.storage_units
    return [s for s in su.index if not takes(n, s, SHIFTING) and takes(n, s, SMOOTHING)]


def schedule(n: "pypsa.Network", names: list[str], snapshots) -> pd.DataFrame:
    """``s(t)`` per unit: the smoothing controller's series where it has one, else 0."""
    out = pd.DataFrame(0.0, index=pd.Index(snapshots), columns=names)
    series = n.storage_units_t.get(SCHEDULE)
    if series is not None:
        for s in names:
            if s in series.columns:
                out[s] = series[s].reindex(out.index).astype(float).fillna(0.0)
    return out


def _wrap_with_bess_roles(network: "pypsa.Network", user_fn, log_queue=None):
    """Chain the schedule rows after ``user_fn``; ``user_fn`` unchanged when no unit is load-side only."""
    if not scheduled(network):
        return user_fn

    def bess_roles_fn(n, snapshots):
        if user_fn is not None:
            user_fn(n, snapshots)
        add_rows(n, log_queue)

    return bess_roles_fn


def add_rows(n: "pypsa.Network", log_queue=None) -> None:
    import xarray as xr

    m = n.model
    if "StorageUnit-p_dispatch" not in m.variables:
        return
    pdis = m.variables["StorageUnit-p_dispatch"]
    names = [s for s in scheduled(n) if s in pdis.indexes["name"]]
    if not names:
        return
    pdis = pdis.sel(name=names)
    pst = m.variables["StorageUnit-p_store"].sel(name=names)
    sns = pdis.indexes["snapshot"]
    s = schedule(n, names, sns)
    rhs = xr.DataArray(s.values, coords=[sns, pd.Index(names, name="name")], dims=["snapshot", "name"])
    m.add_constraints(pdis - pst == rhs, name=ROW)
    _safe_log(log_queue, f"[BESS ROLES] {len(names)} load-side unit(s) follow the smoothing schedule: {', '.join(names)}")
