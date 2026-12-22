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

import re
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
        raise ValueError(
            f"{name}: '{v}' is not a battery role; expected one of {', '.join(r for r in EH_BESS_ROLES if r)}"
        )
    return v


class StoreRoleError(ValueError):
    """A split Store's explicit role takes no smoothing while the Store is flagged ``smoothing_tier``
    (`store_role_source`): bad input data, refused by name wherever the role is read (DC chain 73c)."""


#: Where `store_role` found a Store's role.
EXPLICIT, DERIVED, UNSET = "explicit", "smoothing_tier", "unset"


def store_role_source(stores: pd.DataFrame, name: str) -> tuple[str, str]:
    """``(role, source)`` of split Store ``name`` (DC chain 73, the one reader of a Store's battery role for the
    four-stage table and the sizing loop's BESS floor rows). An explicit ``eh_bess_role`` wins (``EXPLICIT``).
    Unset, a Store flagged ``smoothing_tier`` (`envelope_floors.tag_store`) is load side (``DERIVED``): its
    headroom and SOC band carry the smoothing slice. Otherwise unset (``UNSET``, reserve and shifting). An explicit
    role without smoothing on a ``smoothing_tier`` Store is a contradiction and refused (`StoreRoleError`) by name. The
    adequacy Monte Carlo reads a split Store's role here too (issue 73b): its storage walk, its pocket supply
    and its fingerprint."""
    from services.solver.envelope_floors import _flagged

    role = role_of(stores, name)
    tier = str(name) in _flagged(stores, "smoothing_tier")
    if role:
        if tier and SMOOTHING not in constraint_sets(role):
            raise StoreRoleError(
                f"Store {name}: {COLUMN} = '{role}' takes no smoothing, but the Store is flagged "
                "smoothing_tier; set one of the two"
            )
        return role, EXPLICIT
    return ("load_side", DERIVED) if tier else ("", UNSET)


def store_role(stores: pd.DataFrame, name: str) -> str:
    """The battery role of split Store ``name`` (`store_role_source`)."""
    return store_role_source(stores, name)[0]


def constraint_sets(role: str) -> frozenset[str]:
    """The constraint sets a role takes: a subset of {smoothing, reserve, shifting}."""
    return _SETS[role]


def hourly_credit(role: str) -> bool:
    """Whether a battery of ``role`` moves energy between hours of its own choosing: in the LP (no schedule row)
    and in the adequacy Monte Carlo's storage walk (`services.adequacy.mc`), the one rule for both. A load-side
    unit does not: its ride-through is sub-hourly (issue 07), so no hourly discharge is credited to it."""
    return SHIFTING in constraint_sets(role)


def takes(n: pypsa.Network, name: str, what: str) -> bool:
    """Whether StorageUnit ``name`` takes constraint set ``what``."""
    return what in constraint_sets(role_of(n.storage_units, name))


def scheduled(n: pypsa.Network) -> list[str]:
    """The StorageUnits that get the schedule row: smoothing without shifting (load-side only)."""
    su = n.storage_units
    return [s for s in su.index if not hourly_credit(role_of(su, s))]


def schedule(n: pypsa.Network, names: list[str], snapshots) -> pd.DataFrame:
    """``s(t)`` per unit at ``snapshots``: the smoothing controller's series where it has a column, else 0.
    ValueError names the unit whose series does not cover the network's snapshots one to one or holds a
    gap (NaN): a schedule is never padded or guessed."""
    out = pd.DataFrame(0.0, index=pd.Index(snapshots), columns=names)
    series = n.storage_units_t.get(SCHEDULE)
    if series is None:
        return out
    for s in names:
        if s not in series.columns:
            continue
        col = series[s]
        if len(col) != len(n.snapshots) or not col.index.equals(n.snapshots):
            raise ValueError(
                f"{s}: the smoothing schedule ({SCHEDULE}) has {len(col)} rows that are not the "
                f"network's {len(n.snapshots)} snapshots"
            )
        if col.isna().any():
            raise ValueError(
                f"{s}: the smoothing schedule ({SCHEDULE}) has a gap (NaN) at "
                f"{col.index[col.isna()][0]}"
            )
        out[s] = col.reindex(out.index).astype(float)
    return out


_BATTERY_NAME = re.compile(r"batter|bess|\bli[ -]?ion|lithium|\blfp\b")


def is_battery(carrier) -> bool:
    """A battery by its carrier's name (battery, BESS, Li-ion): a role on any other storage is flagged."""
    return bool(_BATTERY_NAME.search(str(carrier or "").lower()))


def cells_wear(component: str, carrier) -> bool:
    """Whether a storage asset has cells that wear out by the battery curve: the one rule of the sizing
    (`battery_wear`), the finance step (`finance_case.can_degrade`) and its stored-case key. A battery by its
    carrier, or a StorageUnit without one; never a tank, a stockpile or pumped hydro."""
    blank = carrier is None or carrier != carrier or not str(carrier).strip()
    return component == "StorageUnit" if blank else is_battery(carrier)


def notes(n: pypsa.Network) -> list[str]:
    """Roles the engine flags by name: a role on a StorageUnit that is not a battery (applied as set, since the
    user chose it), and a load-side role on a Store, whose layout takes no schedule row (not enforced)."""

    def role(frame, name):
        try:
            return role_of(frame, name)
        except ValueError:
            return ""  # a stale value: the readiness row asks for a role, the solve refuses it

    out = []
    su = n.storage_units
    for s in su.index:
        if role(su, s) and not is_battery(su.at[s, "carrier"]):
            out.append(
                f"{s}: a battery role on a storage that is not a battery (carrier "
                f"'{su.at[s, 'carrier']}'); applied as set"
            )
    st = n.stores
    for s in st.index:
        if not hourly_credit(role(st, s)):
            out.append(
                f"{s}: role not enforced in this layout (a Store takes no smoothing-schedule row)"
            )
    return out


def role_column(frame: pd.DataFrame) -> pd.DataFrame | None:
    """``frame``'s role column as text, or None when the column is absent or holds no role, so a network
    without roles hashes as before they existed."""
    if COLUMN not in frame.columns:
        return None
    col = frame[[COLUMN]].fillna("").astype(str)
    return col if (col[COLUMN].str.strip() != "").any() else None


def fingerprint_tags(n: pypsa.Network) -> list[tuple[str, pd.DataFrame]]:
    """The StorageUnit role column and the schedule, as `_network_input_fingerprint` hashes them: only those
    that hold a value. A Store's role is not here: the LP does not read it (no schedule row in that layout);
    the adequacy Monte Carlo does, so it enters `services.adequacy.portfolio.network_fingerprint`."""
    out: list[tuple[str, pd.DataFrame]] = []
    col = role_column(n.storage_units)
    if col is not None:
        out.append(("bess-roles-storage-units/1", col))
    series = n.storage_units_t.get(SCHEDULE)
    if series is not None and not series.empty:
        out.append(("bess-schedule/1", series))
    return out


def _wrap_with_bess_roles(network: pypsa.Network, user_fn, log_queue=None):
    """Chain the schedule rows after ``user_fn``; ``user_fn`` unchanged when no unit is load-side only. Every
    flagged role (`notes`) is logged by name; a bad schedule is refused here, before the solve."""
    for line in notes(network):
        _safe_log(log_queue, f"[BESS ROLES] {line}")
    names = scheduled(network)
    if not names:
        return user_fn
    schedule(network, names, network.snapshots)

    def bess_roles_fn(n, snapshots):
        if user_fn is not None:
            user_fn(n, snapshots)
        add_rows(n, log_queue)

    return bess_roles_fn


def add_rows(n: pypsa.Network, log_queue=None) -> None:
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
    rhs = xr.DataArray(
        s.values, coords=[sns, pd.Index(names, name="name")], dims=["snapshot", "name"]
    )
    m.add_constraints(pdis - pst == rhs, name=ROW)
    _safe_log(
        log_queue,
        f"[BESS ROLES] {len(names)} load-side unit(s) follow the smoothing schedule: {', '.join(names)}",
    )
