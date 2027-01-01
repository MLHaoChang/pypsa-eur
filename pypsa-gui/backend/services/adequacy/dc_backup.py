"""
Battery-based backup in place of diesel (DC grid readiness 03).

A data-centre project's ``DataCentreLoadSpec.backup`` picks how the critical
load is backed on loss of grid: ``genset`` (the template's fleet, unchanged),
``bess`` (battery strings instead of the gensets) or ``hybrid`` (the gensets
plus strings for the critical load the firm gensets leave uncovered).

Sizing (``size_bess``): the shortfall S is the hourly critical peak less the
firm gensets (``site_peak.firm_genset_mw``, already N+k firm; none in
``bess`` mode). Strings of ``string_mw`` cover it: N = ceil(S / string_mw)
strings, N+1 one more, 2N twice N (``redundant_units``, the genset leg of the
cost delta reads the same function). Each string's usable energy is
string_mw × (autonomy_h + ride_through_s / 3600) / η_dispatch; its nameplate
is that over depth of discharge and the end-of-horizon retention. Retention
is 1 when augmentation restores nameplate every year; otherwise calendar fade
over the horizon and cycle fade at the assumed test discharges. The model
carries the usable energy only, so neither depth of discharge nor the fade
allowance leaks into the proof. The ride-through seconds are in the energy
only: the hourly re-dispatch cannot prove them.

Outside an outage the strings hold their charge: their discharge is off
(``p_max_pu`` 0 as a time series) in every normal solve, so they neither
arbitrage nor shave the import peak. The proof (``assess``) islands the
import for the autonomy window at the span of largest critical energy and
lets the strings discharge there only, with the N strings in service (the
redundant ones out) and the gensets less their spare units
(``site_peak.gensets_out``). ``backup_cost_delta`` prices the mode against gensets.
"""

from __future__ import annotations

import copy
import json
import logging
import math
import pathlib
import threading
import time
from typing import Any
from collections.abc import Iterable

import numpy as np

from models.flex_archetypes import BackupSpec, RedundancyTier
from services import fuel_curve
from services.adequacy import critical_load_gate
from services.adequacy.site_peak import BACKUP_STRING_PREFIX as STRING_PREFIX
from services.adequacy.site_peak import BACKUP_SPARE_PREFIX as SPARE_PREFIX
from services.solver.periodized_costs import real_rate
from datetime import UTC

_log = logging.getLogger(__name__)

#: The source of a value the project's backup spec sets.
SET_SOURCE = "the project's backup spec"

#: Where each assumed default comes from (generic engineering; labelled
#: "assumed" in every row until the project replaces it).
SOURCES: dict[str, str] = {
    "autonomy_h": "assumed: hours of critical-load autonomy the backup is sized for "
    "(generic data-centre practice, replace with the project's design basis)",
    "ride_through_s": "assumed: the DC template's island bridge time (sidecar bridge_s)",
    "string_mw": "assumed: one battery string (PCS block) per 5 MW, generic MV BESS practice",
    "round_trip_efficiency": "assumed: Li-ion AC round-trip efficiency, generic",
    "depth_of_discharge": "assumed: usable share of nameplate energy, generic Li-ion",
    "calendar_fade_per_year": "assumed: Li-ion calendar fade, generic (the defaults pack's "
    "degradation rows are blank placeholders)",
    "cycle_fade_per_full_cycle": "assumed: Li-ion fade per full cycle, generic",
    "test_cycles_per_year": "assumed: one full-depth test discharge a month",
    "augmentation_policy": "assumed: restore_to_nameplate, augmentation restores the "
    "faded MWh every year",
    "redundancy": "the DC load spec's redundancy tier",
    "genset_run_hours_per_year": "assumed: genset test and maintenance run hours a year",
    "fuel_price_per_mwh_fuel": "assumed: fuel price per MWh of fuel (the defaults pack has "
    "no fuel row)",
    "heat_rate_mwh_fuel_per_mwh_el": "the DC load spec's genset heat rate",
    "heat_rate_default": "assumed: GensetSpec's default heat rate (a diesel figure; the "
    "defaults pack has no gas-genset efficiency row)",
}

_BACKUP_KEYS = ("autonomy_h", "ride_through_s", "string_mw", "test_cycles_per_year")
_BESS_KEYS = (
    "round_trip_efficiency",
    "depth_of_discharge",
    "calendar_fade_per_year",
    "cycle_fade_per_full_cycle",
    "augmentation_policy",
)
_UNITS = {
    "autonomy_h": "h",
    "ride_through_s": "s",
    "string_mw": "MW",
    "test_cycles_per_year": "full cycles/year",
    "round_trip_efficiency": "per unit",
    "depth_of_discharge": "per unit",
    "calendar_fade_per_year": "share of nameplate/year",
    "cycle_fade_per_full_cycle": "share of nameplate/full cycle",
    "augmentation_policy": "",
    "redundancy": "",
}


class DcBackupError(ValueError):
    """A backup that cannot be sized, proved or priced, naming the field."""

    def __init__(self, message: str, field: str):
        super().__init__(message)
        self.field = field


class DcBackupBusy(Exception):
    """The project's template marker stayed locked past its bound (another
    marker write or an undo holds it): nothing was stored; retry."""


#: One request's solves grow with the investment periods: past this, no further period's window is started.
#: Well under the page's own wait (DC_BACKUP_ASSESS_TIMEOUT_MS, 300 s), so the running window can end and the
#: periods left out can still be named.
ASSESS_TIME_LIMIT_S = 180.0

#: Projects whose assessment is running (one at a time for each).
_ASSESSING: set[str] = set()
_ASSESSING_LOCK = threading.Lock()


def _finite(name: str, *values) -> None:
    for v in values:
        arr = np.asarray(v, dtype=float)
        if not np.isfinite(arr).all():
            raise DcBackupError(f"{name}: not a finite number", name)


def _check_years(years) -> None:
    if not isinstance(years, (int, np.integer)) or years < 1:
        raise DcBackupError(
            f"analysis_years: the horizon must be at least 1 year, got {years}",
            "analysis_years",
        )


def redundant_units(
    shortfall_mw: float, unit_mw: float, redundancy: RedundancyTier
) -> tuple[int, int]:
    """``(N, total)`` units of ``unit_mw`` covering ``shortfall_mw`` at the
    tier: N = ceil(shortfall / unit), N+1 = N + 1, 2N = 2 × N. The strings
    and the genset leg of the cost delta both read it."""
    _finite("unit_mw", unit_mw)
    _finite("shortfall_mw", shortfall_mw)
    if unit_mw <= 0:
        raise DcBackupError("unit_mw: must be > 0", "unit_mw")
    n = math.ceil(shortfall_mw / unit_mw - 1e-9) if shortfall_mw > 1e-9 else 0
    if n == 0:
        return 0, 0
    return n, {"N": n, "N+1": n + 1, "2N": 2 * n}[redundancy]


def test_cycles(backup: BackupSpec, years: int) -> float:
    """Full-depth test cycles over the horizon, the cycle fade's clock."""
    return backup.test_cycles_per_year * years


test_cycles.__test__ = False  # not a pytest test


def retention(backup: BackupSpec, years: int) -> float:
    """End-of-horizon share of nameplate energy the strings keep: 1 when
    augmentation restores it every year, else calendar × cycle fade."""
    if backup.bess.augmentation_policy == "restore_to_nameplate":
        return 1.0
    return _kept(backup, _fade_span(backup, years))


def _kept(backup: BackupSpec, years: float) -> float:
    """The one fade curve (sizing and augmentation, GK B F7): the share of
    nameplate kept after ``years`` of calendar × cycle fade, compounded."""
    b = backup.bess
    return (1.0 - b.calendar_fade_per_year) ** years * (
        1.0 - b.cycle_fade_per_full_cycle * test_cycles(backup, years)
    )


def _fade_span(backup: BackupSpec, years: int) -> int:
    """Years of fade the nameplate must cover: the horizon, or under
    ``fixed_years`` the longest stretch between augmentations (and to the
    horizon's end), since each augmentation restores the fade before it.
    Sizing for the whole horizon there would pay the fade twice."""
    b = backup.bess
    if b.augmentation_policy != "fixed_years":
        return years
    marks = [0, *sorted(y for y in set(b.augmentation_years) if 1 <= y < years), years]
    return max(later - earlier for earlier, later in zip(marks, marks[1:]))


def _inputs(
    backup: BackupSpec, redundancy: RedundancyTier, years: int
) -> list[dict[str, Any]]:
    set_backup = backup.model_fields_set
    set_bess = backup.bess.model_fields_set if "bess" in set_backup else set()
    # A set value's source is the spec; the SOURCES text describes the
    # assumed default only (GK B K5: a set "none" never reads "restores").
    rows = [
        {
            "key": k,
            "value": getattr(backup, k),
            "unit": _UNITS[k],
            "assumed": k not in set_backup,
            "source": SOURCES[k] if k not in set_backup else SET_SOURCE,
        }
        for k in _BACKUP_KEYS
    ]
    rows += [
        {
            "key": k,
            "value": getattr(backup.bess, k),
            "unit": _UNITS[k],
            "assumed": k not in set_bess,
            "source": SOURCES[k] if k not in set_bess else SET_SOURCE,
        }
        for k in _BESS_KEYS
    ]
    if backup.reserve_headroom_h:
        rows.append(
            {
                "key": "reserve_headroom_h",
                "value": backup.reserve_headroom_h,
                "unit": "h",
                "assumed": False,
                "source": SET_SOURCE,
            }
        )
    rows.append(
        {
            "key": "redundancy",
            "value": redundancy,
            "unit": "",
            "assumed": False,
            "source": SOURCES["redundancy"],
        }
    )
    cycles = test_cycles(backup, years)
    rows.append(
        {
            "key": "retention",
            "value": retention(backup, years),
            "unit": "per unit",
            "assumed": "test_cycles_per_year" not in set_backup,
            "source": (
                f"{backup.bess.augmentation_policy}: calendar fade over {years} years "
                f"and cycle fade at {cycles:g} assumed test cycles "
                f"({backup.test_cycles_per_year:g} a year)"
            ),
        }
    )
    return rows


def size_bess(
    critical_mw: Iterable[float] | float,
    *,
    firm_genset_mw: float,
    backup: BackupSpec,
    redundancy: RedundancyTier,
    years: int,
) -> dict[str, Any]:
    """The backup strings for ``backup.mode`` over a horizon of ``years``.

    ``critical_mw`` is the hourly critical load; ``firm_genset_mw`` the
    committed fleet's firm MW (ignored in ``bess`` mode, where the gensets
    go). Returns the shortfall, string counts, power, nameplate and usable
    energy, the retention and the labelled inputs. ``genset`` mode sizes
    nothing. Non-finite inputs, a horizon under a year and fade past
    nameplate are refused (``DcBackupError``)."""
    crit = np.atleast_1d(np.asarray(critical_mw, dtype=float))
    _finite("critical_load_mw", crit)
    _finite("firm_genset_mw", firm_genset_mw)
    _check_years(years)
    b = backup.bess
    _finite(
        "backup",
        backup.autonomy_h,
        backup.ride_through_s,
        backup.string_mw,
        backup.test_cycles_per_year,
        b.round_trip_efficiency,
        b.depth_of_discharge,
        b.calendar_fade_per_year,
        b.cycle_fade_per_full_cycle,
    )
    peak = float(np.max(crit, initial=0.0))
    base = {
        "mode": backup.mode,
        "critical_peak_mw": peak,
        "string_mw": backup.string_mw,
        "redundancy": redundancy,
        "years": years,
        "duration_h": backup.autonomy_h + backup.ride_through_s / 3600.0,
        "inputs": _inputs(backup, redundancy, years),
        "notes": [
            "ride_through_seconds_in_energy_only: the hourly re-dispatch cannot "
            "prove the sub-hour bridge"
        ],
    }
    if backup.mode == "genset":
        return {
            **base,
            "firm_genset_mw": firm_genset_mw,
            "shortfall_mw": 0.0,
            "strings_n": 0,
            "strings": 0,
            "p_mw": 0.0,
            "e_mwh_per_string": 0.0,
            "e_usable_mwh_per_string": 0.0,
            "e_mwh": 0.0,
            "retention": 1.0,
            "eta_dispatch": 1.0,
        }
    g = 0.0 if backup.mode == "bess" else max(0.0, float(firm_genset_mw))
    short = max(0.0, peak - g)
    keep = retention(backup, years)
    if keep <= 1e-6:
        raise DcBackupError(
            f"backup.bess: the strings fade to {keep:.3g} of nameplate within {years} years "
            "without augmentation; set an augmentation policy or lower the fade",
            "backup.bess.augmentation_policy",
        )
    eta_d = math.sqrt(b.round_trip_efficiency)
    backup_usable = backup.string_mw * base["duration_h"] / eta_d
    # Reserve headroom (DC 06): extra usable energy above the backup energy,
    # bought at the same DoD and retention; the backup energy stays the floor.
    headroom = backup.string_mw * backup.reserve_headroom_h / eta_d
    usable = backup_usable + headroom
    nameplate = usable / (b.depth_of_discharge * keep)
    n, total = redundant_units(short, backup.string_mw, redundancy)
    extra = (
        {
            "e_backup_usable_mwh_per_string": backup_usable if total else 0.0,
            "e_headroom_usable_mwh_per_string": headroom if total else 0.0,
        }
        if backup.reserve_headroom_h
        else {}
    )
    return {
        **base,
        "firm_genset_mw": g,
        "shortfall_mw": short,
        "strings_n": n,
        "strings": total,
        "p_mw": total * backup.string_mw,
        "e_mwh_per_string": nameplate if total else 0.0,
        "e_usable_mwh_per_string": usable if total else 0.0,
        "e_mwh": total * nameplate,
        "retention": keep,
        "eta_dispatch": eta_d,
        **extra,
    }


# ── The outage window ───────────────────────────────────────────────────


def _periods(n) -> np.ndarray:
    idx = n.snapshots
    if getattr(idx, "nlevels", 1) > 1:
        return np.asarray(idx.get_level_values(0))
    return np.zeros(len(idx), dtype=int)


def outage_window(
    critical: np.ndarray,
    hours: np.ndarray,
    autonomy_h: float,
    periods: np.ndarray | None = None,
    tie: np.ndarray | None = None,
) -> dict[str, Any]:
    """The islanding window: for each start, the fewest snapshots whose
    hours (``hours``, the ``stores`` weighting: hours per snapshot) sum to at
    least ``autonomy_h``, within one investment period; the start with the
    largest critical energy over its window wins (the worst case for an
    energy-limited battery; ties: the most ``tie`` energy, then the earliest). A window that would run
    past the end of its period is not a candidate (the window shifts back,
    never shortens). ``{start, snapshots, hours, energy_mwh}``. A horizon
    (or every period) shorter than ``autonomy_h`` is refused."""
    crit = np.asarray(critical, dtype=float)
    w = np.asarray(hours, dtype=float)
    _finite("critical_load_mw", crit)
    _finite("snapshot hours", w)
    per = np.zeros(crit.size, dtype=int) if periods is None else np.asarray(periods)
    best: dict[str, Any] | None = None
    best_tie = 0.0
    for s in range(crit.size):
        acc, e, k, e2 = 0.0, 0.0, 0, 0.0
        while s + k < crit.size and per[s + k] == per[s] and acc < autonomy_h - 1e-9:
            acc += w[s + k]
            e += crit[s + k] * w[s + k]
            e2 += 0.0 if tie is None else tie[s + k] * w[s + k]
            k += 1
        if acc < autonomy_h - 1e-9:
            continue
        if (
            best is None
            or e > best["energy_mwh"] + 1e-9
            or (e > best["energy_mwh"] - 1e-9 and e2 > best_tie + 1e-9)
        ):
            best = {"start": s, "snapshots": k, "hours": acc, "energy_mwh": e}
            best_tie = e2
    if best is None:
        raise DcBackupError(
            f"backup.autonomy_h: a {autonomy_h:g} h outage is longer than the modelled "
            f"horizon ({float(w.sum()):g} h)",
            "backup.autonomy_h",
        )
    return best


# ── The network and island sidecar in the chosen mode ───────────────────


def network_window(n, critical: np.ndarray, autonomy_h: float) -> dict[str, Any]:
    """``outage_window`` on network ``n``: elapsed hours are the ``stores``
    weightings (1 h per snapshot in the DC templates), never ``generators``,
    which annualise a representative week (GK A ruling 2)."""
    window = outage_window(
        critical,
        n.snapshot_weightings["stores"].to_numpy(dtype=float),
        autonomy_h,
        _periods(n),
    )
    return _stamp(n, window)


def period_windows(
    critical: np.ndarray,
    hours: np.ndarray,
    autonomy_h: float,
    periods: np.ndarray,
    in_service_mw: dict,
) -> list[dict[str, Any]]:
    """The windows the proof tries. In every investment period: the one with
    the most critical energy and, where the load passes the MW in service
    (``in_service_mw[period]``), the one with the most energy above it. A
    period shorter than ``autonomy_h`` has none; a horizon of only such
    periods is refused."""
    crit = np.asarray(critical, dtype=float)
    w = np.asarray(hours, dtype=float)
    per = np.asarray(periods)
    out: list[dict[str, Any]] = []
    for p in dict.fromkeys(per.tolist()):
        at = np.flatnonzero(per == p)
        if w[at].sum() < autonomy_h - 1e-9:
            continue
        above = np.clip(crit[at] - in_service_mw[p], 0.0, None)
        loads = [crit[at], above] if above.any() else [crit[at]]
        starts = {}
        for load in loads:
            s = outage_window(load, w[at], autonomy_h, tie=crit[at])
            k = s["snapshots"]
            starts[int(at[s["start"]])] = {
                **s,
                "start": int(at[s["start"]]),
                "energy_mwh": float(
                    (crit[at] * w[at])[s["start"] : s["start"] + k].sum()
                ),
            }
        out += [starts[i] for i in sorted(starts)]
    if not out:
        outage_window(crit, w, autonomy_h, per)  # raises: longer than every period
    return out


def critical_loads(island: dict | None) -> list[str]:
    """The loads the island sidecar marks critical."""
    units = (island or {}).get("units") or {}
    return [
        u for u, d in units.items() if d.get("kind") == "load" and d.get("critical")
    ]


def critical_in_service(n, island: dict | None) -> tuple[np.ndarray, list[str]]:
    """The hourly critical load a backup is sized for, and the note that names
    the critical loads that are switched off. Refused when every one is off."""
    from services.adequacy.demand import (
        NoLoadInService,
        loads_off,
        loads_off_note,
        refuse_no_load,
    )
    from services.adequacy.site_peak import named_load

    crit = [c for c in critical_loads(island) if c in n.loads.index]
    try:
        refuse_no_load(n, crit, "critical load")
    except NoLoadInService as exc:
        raise DcBackupError(f"backup: {exc}", "backup.mode") from exc
    off = [x for x in loads_off(n) if x in crit]
    return named_load(n, crit), [loads_off_note(off)] if off else []


def genset_units(n, island: dict | None) -> list[str]:
    """The sidecar's genset units that are Generators of ``n``."""
    from services.adequacy.site_peak import genset_names

    return genset_names(n, island)


def _powers_a_bus(n, link: str) -> bool:
    """One of the Link's outputs, each with an efficiency of its own, is electric."""
    from services.adequacy.site_peak import electric_bus

    for col in n.links.columns:
        port = col[3:]
        bus = n.links.at[link, col] if col.startswith("bus") else None
        if not port.isdigit() or port == "0" or bus not in n.buses.index:
            continue
        eff = "efficiency" + ("" if port == "1" else port)
        series = n.links_t[eff] if eff in n.links_t else {}
        share = series[link].max() if link in series else n.links.at[link, eff]
        if electric_bus(n, bus) and float(share) > 0:
            return True
    return False


def link_gensets(n, island: dict | None, period) -> list[str]:
    """The gensets that are Links from a fuel bus: the sidecar's, and a Link the
    sidecar does not list that can turn a fuel into power in ``period``. This
    module sizes, prices and takes out Generators only, so a proof with one is
    not shown: the Link would run through the outage, its spare included."""
    from services import dc_cooling_plant
    from services.adequacy.activity import active_mask
    from services.adequacy.site_peak import electric_bus

    units = (island or {}).get("units") or {}
    links = n.links
    solved = n.is_solved and "p_nom_opt" in links.columns
    out = []
    for k, on in active_mask(n, "Link", period).items():
        size = (
            "p_nom_opt" if solved and bool(links.at[k, "p_nom_extendable"]) else "p_nom"
        )
        if units.get(k, {}).get("kind") == "genset" or (
            on
            and not float(links.at[k, size]) <= 1e-3  # an unknown size counts
            and not electric_bus(n, links.at[k, "bus0"])
            and k != dc_cooling_plant.DISCHARGE  # a cold store burns nothing
            and _powers_a_bus(n, k)
        ):
            out.append(str(k))
    return out


def uncounted_plants(n, island: dict | None, period) -> list[str]:
    """The Generators that can carry the outage in ``period``, connected to a
    critical load without the import, and are no genset of the sidecar (a gas
    turbine candidate): they would run through it uncounted, their spare included.
    Sun, wind and river plants follow their own profile and count as they are."""
    from services.adequacy.site_peak import (
        electric_bus,
        genset_units_in_service,
        import_links,
    )
    from services.adequacy.slack import is_slack_carrier, is_slack_name
    from services.profile_gen.families import is_weather_carrier
    from services.solver.adequacy import _reach

    units = (island or {}).get("units") or {}
    near: dict[str, set[str]] = {}
    for branches in (n.lines, n.transformers, n.links.drop(import_links(n))):
        for a, b in zip(branches.bus0, branches.bus1):
            near.setdefault(a, set()).add(b)
            near.setdefault(b, set()).add(a)
    site = _reach(
        {n.loads.at[c, "bus"] for c in critical_loads(island) if c in n.loads.index},
        near,
    )
    names = [
        g
        for g, carrier in n.generators.carrier.items()
        if units.get(g, {}).get("kind") != "genset"
        and n.generators.at[g, "bus"] in site
        and electric_bus(n, n.generators.at[g, "bus"])
        and not (is_slack_name(g) or is_slack_carrier(carrier))
        and not (is_weather_carrier(carrier) or str(carrier).lower() == "ror")
    ]
    return sorted({u for _mw, u in genset_units_in_service(n, {}, names, period)})


def _names(gensets: list[str], most: int = 5) -> str:
    """The first ``most`` names, and how many more there are."""
    more = len(gensets) - most
    return ", ".join(f"“{g}”" for g in gensets[:most]) + (
        f" and {more} more" if more > 0 else ""
    )


def string_bus(n, island: dict | None) -> str:
    """Where the strings connect: the gensets' bus (they replace or join the
    fleet), else the bus of the largest critical load."""
    gens = genset_units(n, island)
    if gens:
        return str(n.generators.at[gens[0], "bus"])
    crit = [c for c in critical_loads(island) if c in n.loads.index]
    if not crit:
        raise DcBackupError(
            "backup: the island sidecar marks no critical load in the network",
            "backup.mode",
        )
    from services.adequacy.site_peak import named_load

    return str(
        n.loads.at[max(crit, key=lambda c: float(named_load(n, [c]).max())), "bus"]
    )


def string_names(sizing: dict[str, Any], count: int | None = None) -> list[str]:
    """The strings ``apply_backup`` adds for ``sizing``: the N the redundancy
    rule needs, then the spares (named ``SPARE_PREFIX``); site_peak credits
    the N only (GK A Q2). ``count`` (None: all of ``sizing["strings"]``) adds
    fewer, for the proof with the redundant strings out."""
    total = int(sizing["strings"])
    count = total if count is None else min(count, total)
    need = min(count, int(sizing["strings_n"]))
    return [f"{STRING_PREFIX}{i}" for i in range(1, need + 1)] + [
        f"{SPARE_PREFIX}{j}" for j in range(1, count - need + 1)
    ]


def apply_backup(
    n,
    island: dict,
    sizing: dict[str, Any],
    backup: BackupSpec,
    *,
    in_service: int | None = None,
    energy_scale: float = 1.0,
) -> dict:
    """Edit ``n`` in place to ``sizing``'s mode and return the matching
    island sidecar (a copy). ``genset`` changes nothing.

    ``bess`` removes the sidecar's gensets (committed and candidates) and
    their N+k and fuel requirements, and the island is formed seamlessly by
    the strings; ``bess`` and ``hybrid`` add the strings as committed
    StorageUnits ``backup_bess_<i>`` at the gensets' bus, each ``string_mw``
    with the usable energy only (``max_hours`` = usable / string_mw), √RTE
    each way, discharge held off (``p_max_pu`` 0 at every snapshot; the
    proof opens its window), grid-forming in the sidecar and listed as
    ride-through storage with ``sustained_h`` = ``autonomy_h``.
    ``in_service`` (None: all of ``sizing["strings"]``) adds fewer, for the
    proof with the redundant strings out; ``energy_scale`` scales the usable
    energy (tests)."""
    import copy

    import pandas as pd

    out = copy.deepcopy(island)
    mode = sizing["mode"]
    if mode == "genset":
        return out
    units, req = out.setdefault("units", {}), out.setdefault("requirements", {})
    bus = string_bus(n, island)
    if mode == "bess":
        for g in genset_units(n, island):
            n.remove("Generator", g)
        for u in [u for u, d in units.items() if d.get("kind") == "genset"]:
            units.pop(u)
        req.pop("genset_redundancy_n", None)
        req.pop("fuel_autonomy_h", None)
        # No genset joins: the strings form the island from 0+.
        req["scenarios"] = ["seamless"]
    count = (
        sizing["strings"] if in_service is None else min(in_service, sizing["strings"])
    )
    eta = sizing["eta_dispatch"]
    hours = sizing["e_usable_mwh_per_string"] * energy_scale / backup.string_mw
    a = lambda v: {"value": v, "source": "assumed"}  # noqa: E731
    gfm = {
        "kind": "bess",
        "control": "gfm_droop",
        "pf_rated": a(0.95),
        "droop_pct": a(4.0),
        "q_droop_pct": a(4.0),
        "tau_f_s": a(0.1),
        "i_max_pu": a(1.2),
        "k_gfm_min": a(1.0),
    }
    names = string_names(sizing, count)
    carrier = "battery" if "battery" in n.carriers.index else ""
    for name in names:
        n.add(
            "StorageUnit",
            name,
            bus=bus,
            carrier=carrier,
            p_nom=backup.string_mw,
            max_hours=hours,
            efficiency_store=eta,
            efficiency_dispatch=eta,
            cyclic_state_of_charge=True,
        )
        units[name] = copy.deepcopy(gfm)
    if names:
        if "cyclic_state_of_charge_per_period" in n.storage_units.columns:
            n.storage_units.loc[names, "cyclic_state_of_charge_per_period"] = True
        hold = pd.DataFrame(0.0, index=n.snapshots, columns=names)
        n.storage_units_t.p_max_pu = pd.concat(
            [n.storage_units_t.p_max_pu.drop(columns=names, errors="ignore"), hold],
            axis=1,
        )
    req["ride_through_storage"] = [*(req.get("ride_through_storage") or []), *names]
    req["sustained_h"] = {"value": backup.autonomy_h, "source": "assumed"}
    return out


# ── Investment case: the cost delta against gensets ─────────────────────

#: The pack rows the cost delta reads (``pack_prices``).
PACK_KEYS: tuple[str, ...] = (
    "gas-genset.investment.overnight",
    "gas-genset.investment.fom_share",
    "gas-genset.investment.lifetime",
    "battery.power.overnight",
    "battery.power.fom_share",
    "battery.power.lifetime",
    "battery.energy.overnight",
    "battery.energy.fom_share",
    "battery.energy.lifetime",
)

#: The gas genset's electrical efficiency: the heat rate is its inverse
#: when no genset spec gives one (GK B K4). Optional: absent, the spec's
#: assumed default is used and labelled so.
EFFICIENCY_KEY = "gas-genset.investment.efficiency"

#: Pack rows a blank value means 0 for: technology-data books the battery's
#: fixed O&M on the inverter (power part) only, so the pack leaves the
#: storage part's FOM blank (its own row says so).
BLANK_IS_ZERO: tuple[str, ...] = ("battery.energy.fom_share",)

#: The honest limits of the comparison, shown with it.
# GK B L8: the headroom is a cost here and earns only through reserve products.
HEADROOM_NOTE = (
    "reserve headroom is costed with no revenue: it earns only through the "
    "reserve products' settlement, and with no products it earns nothing"
)
COST_NOTES: tuple[str, ...] = (
    "real terms in the pack's money year at a real discount rate, no escalation",
    "horizon end: remaining_life_annuity on every purchase of both legs "
    "(finance.replacements.TerminalTerm: base × annuity(r, L) × annuity_pv_factor(r, remaining))",
    "genset run hours are charged at full output",
    "test-cycle charging losses of the strings are not charged",
    "hybrid keeps the committed genset fleet (its proof's) and adds the strings, "
    "against the all-genset fleet",
    "fade and augmentation are the backup spec's (the pack's degradation rows are blank)",
    "the gensets' variable upkeep per MWh is not charged",
)


def pack_prices(version: str, region: str | None = None) -> dict[str, Any]:
    """The cost delta's prices from defaults pack ``version``: each of
    ``PACK_KEYS`` plus the discount rate (real), currency, money year and the
    pack's identity. A missing or blank row (other than ``BLANK_IS_ZERO``)
    is refused (``DcBackupError``)."""
    from services.library.defaults_pack.loader import load_defaults_pack

    pack = load_defaults_pack(version, region=region)
    rows = {r.key: r for r in pack.cost_values}
    prices: dict[str, Any] = {}
    blank: list[str] = []
    for key in PACK_KEYS:
        row = rows.get(key)
        if row is not None and row.value is None and key in BLANK_IS_ZERO:
            prices[key] = 0.0
            blank.append(key)
            continue
        if row is None or row.value is None:
            raise DcBackupError(
                f"defaults pack {pack.version} has no value for {key}", "defaults_pack"
            )
        prices[key] = float(row.value)
    years_seen = {
        rows[k].money_year for k in PACK_KEYS if getattr(rows[k], "money_year", None)
    }
    if len(years_seen) > 1:
        raise DcBackupError(
            f"defaults pack {pack.version}: the cost rows are in different "
            f"money years {sorted(years_seen)}",
            "defaults_pack",
        )
    money_year = next(iter(years_seen), None)
    eff = rows.get(EFFICIENCY_KEY)
    if eff is not None and eff.value is not None:
        prices[EFFICIENCY_KEY] = float(eff.value)
    currency = (
        pack.region_info.currency
        if pack.region_info is not None
        else pack.finance.currency
    )
    return {
        **prices,
        "discount_rate": float(pack.finance.discount_rate.value),
        "currency": currency,
        "money_year": money_year,
        "source": f"defaults pack {pack.pack_id} {pack.version}",
        "blank_as_zero": blank,
    }


def finance_rate(finance: dict | None, assumed: dict | None = None) -> dict[str, Any]:
    """The discount-rate kwargs of ``backup_cost_delta`` from the finance
    case (``SolverConfig.finance``, ``FinanceInputs``), on the IC engine's
    basis (GK B K3): ``wacc_nominal`` is made real with the case's
    ``inflation`` when ``price_basis`` is nominal, and read as real when it
    is real. No case or no rate: the pack's rate (real, assumed), with the
    reason. A nominal rate without inflation, or an invalid case, is refused.
    ``assumed`` (``SolverConfig.finance_assumed``): while ``wacc_nominal``
    still equals the template's shipped value, the rate is assumed too
    (WALK-IMPROVE-1 b)."""
    from pydantic import ValidationError

    from models.finance import FinanceInputs

    if not finance:
        return {"rate": None, "rate_note": "no finance case"}
    try:
        fin = FinanceInputs.model_validate(finance)
    except ValidationError as exc:
        raise DcBackupError(
            f"finance: the finance case cannot be read ({exc.errors()[0]['msg']})",
            "finance",
        ) from None
    if fin.wacc_nominal is None:
        return {"rate": None, "rate_note": "the finance case sets no wacc_nominal"}
    shipped = (assumed.get("wacc_nominal") or {}) if isinstance(assumed, dict) else {}
    flag = {"rate_assumed": True} if shipped.get("value") == fin.wacc_nominal else {}
    if fin.price_basis == "real":
        return {
            "rate": fin.wacc_nominal,
            "inflation": None,
            "rate_is_real": True,
            **flag,
        }
    if fin.inflation is None:
        # GK B F3: never a nominal rate read as real, never an assumed 0.
        raise DcBackupError(
            "finance.inflation: the finance case's wacc_nominal is nominal and has no "
            "inflation to make it real; set finance.inflation or price_basis real",
            "finance.inflation",
        )
    return {"rate": fin.wacc_nominal, "inflation": fin.inflation, **flag}


def _repurchase_years(life: float, years: int) -> list[int]:
    """Years (1..years) a part bought in year 0 is bought again (one bought
    in the final year serves the residual only)."""
    k, out = 1, []
    # Half-years round up (never banker's round(): 2.5 → 3, GK B rider).
    while math.floor(k * life + 0.5) <= years:
        out.append(int(math.floor(k * life + 0.5)))
        k += 1
    return out


def _augmentation(
    backup: BackupSpec, e_mwh: float, years: int, restarts: Iterable[int] = ()
) -> np.ndarray:
    """MWh of cells bought each year (index 0..years) to restore fade, on
    the sizing's fade curve (``_kept``, GK B F7): an augmentation after a
    gap of g years buys E·(1 − kept over g). ``restore_to_nameplate`` is
    g = 1 every year; ``fixed_years`` uses each actual gap."""
    b = backup.bess
    out = np.zeros(years + 1)
    if b.augmentation_policy == "restore_to_nameplate":
        out[1:] = e_mwh * (1.0 - _kept(backup, 1))
    elif b.augmentation_policy == "fixed_years":
        last = 0
        for y in sorted(set(b.augmentation_years)):
            if 1 <= y <= years:
                # An energy repurchase (``restarts``) brings new cells: the
                # gap counts from it (GK B 27 rider).
                last = max([last, *(ry for ry in restarts if ry <= y)])
                out[y] = e_mwh * (1.0 - _kept(backup, y - last))
                last = y
    return out


def genset_fleet_mw(
    critical_peak_mw: float, unit_mw: float, redundancy: RedundancyTier
) -> float:
    """The genset fleet a genset backup needs for the critical peak: units of
    ``unit_mw`` at the redundancy tier (``redundant_units``, as the strings)."""
    _n, total = redundant_units(critical_peak_mw, unit_mw, redundancy)
    return total * unit_mw


def _part(
    cost: float,
    fom: float,
    life: float,
    years: int,
    r: float,
    extra: Iterable[tuple[int, float]] = (),
) -> dict[str, np.ndarray]:
    """One part's cash (index 0..years): purchases (year 0, each lifetime,
    and ``extra`` (year, cost)), fixed O&M on the year-0 cost, and the
    remaining-life credit of every purchase at the horizon end."""
    from services.finance.replacements import annuity, annuity_pv_factor

    if not life or life < 1:
        raise DcBackupError(
            f"lifetime: a part's lifetime must be at least a year, got {life}",
            "defaults_pack",
        )
    t = years + 1
    capex, fom_c, residual = np.zeros(t), np.zeros(t), np.zeros(t)
    again = _repurchase_years(life, years)
    buys = [(0, cost), *((y, cost) for y in again)]
    for y, c in buys:
        capex[y] += c
        remaining = y + life - years
        if c and remaining > 0:
            residual[years] -= (
                c * annuity(r, life) * annuity_pv_factor(r, min(remaining, life))
            )
    for y, c in extra:
        capex[y] += c
        # Extra cells (augmentation) end with the block they join: at the
        # block purchase before them plus its life (GK B 27), so a later
        # repurchase scraps them and a late buy is credited as the block is.
        block = max([0, *(ry for ry in again if ry <= y)])
        remaining = min(y + life, block + life) - years
        if c and remaining > 0:
            residual[years] -= (
                c * annuity(r, life) * annuity_pv_factor(r, min(remaining, life))
            )
    fom_c[1:] = fom * cost
    return {"capex": capex, "fom": fom_c, "residual": residual}


def fleet_fuel_curve(
    n, gensets: list[str], heat_rate: float, fuel_price: float
) -> dict[str, Any] | None:
    """The backup fleet's fuel rate and cost from its gensets' fuel curves (homer-parity 02c), or None when no
    genset carries one.

    A curved genset burns ``slope + no_load`` MWh of fuel per MWh_e at rated output (the backup runs its MW for
    its run hours, and the no-load fuel is per MW per on-hour) at its own ``fuel_price``; one without a curve
    burns ``heat_rate`` at the backup ``fuel_price``. A mixed fleet is weighted by ``p_nom`` (equal weights when
    every ``p_nom`` is 0).
    """
    curved = [
        g for g in gensets if fuel_curve.curve_of(n.generators.loc[g]) is not None
    ]
    if not curved:
        return None
    w = {g: max(float(n.generators.at[g, "p_nom"]), 0.0) for g in gensets}
    if not sum(w.values()):
        w = dict.fromkeys(gensets, 1.0)
    rate, cost = {}, {}
    for g in gensets:
        curve = fuel_curve.curve_of(n.generators.loc[g])
        if curve is None:
            rate[g], cost[g] = heat_rate, heat_rate * fuel_price
        else:
            slope, no_load, price = curve
            rate[g], cost[g] = slope + no_load, (slope + no_load) * price
    total = sum(w.values())
    plain = [g for g in gensets if g not in curved]
    rule = (
        "the gensets' fuel curves: (slope + no-load fuel) × fuel price at rated output over the run hours"
        + (
            f"; MW-weighted (p_nom) with the backup heat rate and fuel price for {', '.join(plain)}"
            if plain
            else ""
        )
    )
    return {
        "heat_rate": sum(w[g] * rate[g] for g in gensets) / total,
        "cost_per_mwh_el": sum(w[g] * cost[g] for g in gensets) / total,
        "curved": curved,
        "heat_rate_gensets": plain,
        "rule": rule,
    }


def backup_cost_delta(
    sizing: dict[str, Any],
    backup: BackupSpec,
    *,
    genset_mw: float,
    heat_rate: float,
    run_hours_per_year: float,
    years: int,
    prices: dict[str, Any],
    rate: float | None = None,
    inflation: float | None = None,
    run_hours_assumed: bool = True,
    heat_rate_assumed: bool = False,
    heat_rate_source: str | None = None,
    rate_is_real: bool = False,
    rate_note: str | None = None,
    rate_assumed: bool = False,
    kept_genset_mw: float | None = None,
    genset_mw_source: str | None = None,
    fuel_curve_fleet: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """NPV of the backup in ``sizing``'s mode against an all-genset backup.

    Cash runs year 0 (capex, undiscounted) to ``years`` (operation), end of
    year discounting (``services.finance.metrics.npv``) at a real rate: the
    pack's (assumed, real) when ``rate`` is None, else ``rate`` made real
    with ``inflation`` (the finance case's nominal wacc and inflation,
    ``finance_rate``, as the IC engine does; ``rate_is_real``: as given). Each leg's purchases get the remaining-life credit
    at the horizon end (``_part``). Genset leg: ``genset_mw`` × overnight,
    FOM, repurchase at lifetime, fuel = run hours × MW × heat rate
    (MWh_th/MWh_e) × fuel price (per MWh_th); with ``fuel_curve_fleet``
    (`fleet_fuel_curve`, homer-parity 02c) the fleet's MW-weighted fuel rate
    and fuel cost per MWh_e replace the heat rate and fuel price. Battery leg: power and energy
    overnight, FOM, repurchase, and the augmentation MWh at the energy price.
    ``bess`` avoids the genset leg; ``hybrid`` keeps ``kept_genset_mw`` of
    gensets (the fleet its proof dispatches; None: ``genset_mw``) plus the
    strings, against the all-genset ``genset_mw`` (GK B K1); ``genset``'s
    delta is 0. ``delta`` > 0: the chosen
    backup costs more. Missing or non-finite inputs are refused."""
    from services.finance.metrics import npv

    _check_years(years)
    for key in (*PACK_KEYS, "discount_rate"):
        if key not in prices:
            raise DcBackupError(f"prices: no value for {key}", "defaults_pack")
    _finite("prices", *(prices[k] for k in PACK_KEYS), prices["discount_rate"])
    _finite(
        "backup cost inputs",
        genset_mw,
        heat_rate,
        run_hours_per_year,
        backup.fuel_price_per_mwh_fuel,
        sizing["p_mw"],
        sizing["e_mwh"],
    )
    if rate is None:
        r, basis = float(prices["discount_rate"]), "pack discount rate (real, assumed)"
        if rate_note:
            basis += f": {rate_note}"
    elif rate_is_real:
        _finite("discount_rate", rate)
        r, basis = float(rate), f"finance case wacc {rate:g} (real price basis)"
    else:
        _finite("discount_rate", rate, inflation or 0.0)
        r = real_rate(float(rate), inflation or 0.0)
        basis = (
            f"finance case nominal wacc {rate:g} made real with its inflation "
            f"{inflation or 0.0:g}: (1 + r) / (1 + i) − 1"
        )
    if rate is not None and rate_assumed:
        basis += " (the template's shipped wacc, assumed)"
    if r <= -1.0:
        raise DcBackupError(
            f"discount_rate: the real rate {r:g} is not above −100 %", "discount_rate"
        )
    cur = prices.get("currency") or ""
    kept = genset_mw if kept_genset_mw is None else float(kept_genset_mw)
    _finite("kept_genset_mw", kept)
    fc = fuel_curve_fleet
    if fc is not None:
        _finite("fuel curve fleet", fc["heat_rate"], fc["cost_per_mwh_el"])
        rate_th, cost_el = fc["heat_rate"], fc["cost_per_mwh_el"]
    else:
        rate_th, cost_el = heat_rate, None

    def genset_leg(mw):
        part = _part(
            mw * prices["gas-genset.investment.overnight"],
            prices["gas-genset.investment.fom_share"],
            prices["gas-genset.investment.lifetime"],
            years,
            r,
        )
        burn = mw * run_hours_per_year * rate_th
        if fc is None:  # byte-equal to the pre-02c product without a curve
            return (
                part,
                burn,
                np.r_[0.0, [burn * backup.fuel_price_per_mwh_fuel] * years],
            )
        return part, burn, np.r_[0.0, [mw * run_hours_per_year * cost_el] * years]

    g, fuel_mwh_th, fuel = genset_leg(genset_mw)
    hg, _hburn, hfuel = genset_leg(kept)
    p, e = sizing["p_mw"], sizing["e_mwh"]
    aug_mwh = _augmentation(
        backup,
        e,
        years,
        restarts=_repurchase_years(prices["battery.energy.lifetime"], years),
    )
    e_price = prices["battery.energy.overnight"]
    pw = _part(
        p * prices["battery.power.overnight"],
        prices["battery.power.fom_share"],
        prices["battery.power.lifetime"],
        years,
        r,
    )
    en = _part(
        e * e_price,
        prices["battery.energy.fom_share"],
        prices["battery.energy.lifetime"],
        years,
        r,
        extra=[(y, m * e_price) for y, m in enumerate(aug_mwh) if m],
    )
    mode = sizing["mode"]
    genset_cash = g["capex"] + g["fom"] + g["residual"] + fuel
    bess_cash = sum(part[k] for part in (pw, en) for k in ("capex", "fom", "residual"))
    if mode == "genset":
        bess_cash = np.zeros(years + 1)
    kept_cash = hg["capex"] + hg["fom"] + hg["residual"] + hfuel
    chosen = {
        "genset": genset_cash,
        "bess": bess_cash,
        "hybrid": kept_cash + bess_cash,
    }[mode]

    def line(leg, name, cash, unit=cur):
        return {"leg": leg, "line": name, "unit": unit, "npv": npv(r, cash)}

    lines = [
        line("genset", "capex_and_repurchase", g["capex"]),
        line("genset", "fom", g["fom"]),
        line("genset", "fuel", fuel),
        line("genset", "residual_value", g["residual"]),
    ]
    if mode == "hybrid":
        lines += [
            line("hybrid_genset", "capex_and_repurchase", hg["capex"]),
            line("hybrid_genset", "fom", hg["fom"]),
            line("hybrid_genset", "fuel", hfuel),
            line("hybrid_genset", "residual_value", hg["residual"]),
        ]
    if mode != "genset":
        lines += [
            line("bess", "power_capex_and_repurchase", pw["capex"]),
            line("bess", "power_fom", pw["fom"]),
            line(
                "bess", "energy_capex_and_repurchase", en["capex"] - aug_mwh * e_price
            ),
            line("bess", "energy_fom", en["fom"]),
            line("bess", "augmentation", aug_mwh * e_price),
            line("bess", "residual_value", pw["residual"] + en["residual"]),
        ]
    inputs = [
        {
            "key": "genset_mw",
            "value": genset_mw,
            "unit": "MW",
            "assumed": False,
            "source": genset_mw_source
            or "redundant_units on the critical peak (as the strings)",
        },
        *(
            [
                {
                    "key": "hybrid_genset_mw",
                    "value": kept,
                    "unit": "MW",
                    "assumed": False,
                    "source": "the committed genset fleet hybrid keeps (its proof's fleet)",
                }
            ]
            if mode == "hybrid"
            else []
        ),
        {
            "key": "run_hours_per_year",
            "value": run_hours_per_year,
            "unit": "h/year",
            "assumed": run_hours_assumed,
            "source": SOURCES["genset_run_hours_per_year"]
            if run_hours_assumed
            else "the genset spec's run_hours_cap_per_year",
        },
        {
            "key": "heat_rate",
            "value": heat_rate,
            "unit": "MWh_th/MWh_e",
            "assumed": heat_rate_assumed,
            "source": heat_rate_source or SOURCES["heat_rate_mwh_fuel_per_mwh_el"],
        },
        *(
            [
                {
                    "key": "fleet_fuel_mwh_th_per_mwh_el",
                    "value": rate_th,
                    "unit": "MWh_th/MWh_e",
                    "assumed": False,
                    "source": fc["rule"],
                },
                {
                    "key": "fleet_fuel_cost_per_mwh_el",
                    "value": cost_el,
                    "unit": f"{cur}/MWh_e",
                    "assumed": False,
                    "source": fc["rule"],
                },
            ]
            if fc is not None
            else []
        ),
        {
            "key": "fuel_price",
            "value": backup.fuel_price_per_mwh_fuel,
            "unit": f"{cur}/MWh_th",
            "assumed": "fuel_price_per_mwh_fuel" not in backup.model_fields_set,
            "source": SOURCES["fuel_price_per_mwh_fuel"],
        },
        {
            "key": "discount_rate",
            "value": r,
            "unit": "real, per year",
            "assumed": rate is None or rate_assumed,
            "source": basis,
        },
        *(
            {
                "key": k,
                "value": prices[k],
                "unit": "",
                "assumed": False,
                "source": prices.get("source") or "prices",
            }
            for k in PACK_KEYS
        ),
    ]
    headroom = _headroom_mwh(sizing, backup) if mode != "genset" else None
    if headroom is not None:
        # Priced once: it is inside e_mwh, so the energy lines above carry it
        # with the backup energy's DoD, retention and augmentation (GK B L8).
        inputs.append(
            {
                "key": "reserve_headroom_mwh",
                "value": headroom,
                "unit": "MWh",
                "assumed": False,
                "source": f"{backup.reserve_headroom_h:g} h of string power on each string "
                "for reserve products, inside the energy lines at the backup energy's "
                "depth of discharge, retention and augmentation",
            }
        )
    npv_genset, npv_chosen = npv(r, genset_cash), npv(r, chosen)
    return {
        "mode": mode,
        "years": years,
        "discount_rate": r,
        "discount_rate_source": basis,
        "currency": prices.get("currency"),
        "money_year": prices.get("money_year"),
        "source": prices.get("source"),
        "genset_mw": genset_mw,
        "hybrid_genset_mw": kept if mode == "hybrid" else None,
        "run_hours_per_year": run_hours_per_year,
        "run_hours_avoided_per_year": run_hours_per_year if mode == "bess" else 0.0,
        "fuel_mwh_th_avoided_per_year": fuel_mwh_th if mode == "bess" else 0.0,
        "augmentation_mwh": float(aug_mwh.sum()),
        "npv_genset": npv_genset,
        "npv_bess": npv(r, bess_cash),
        "npv_chosen": npv_chosen,
        "delta": None
        if npv_genset is None or npv_chosen is None
        else npv_chosen - npv_genset,
        "lines": lines,
        "inputs": inputs,
        "notes": list(COST_NOTES) + ([HEADROOM_NOTE] if headroom is not None else []),
        **({"reserve_headroom_mwh": headroom} if headroom is not None else {}),
    }


def _headroom_mwh(sizing: dict[str, Any], backup: BackupSpec) -> float | None:
    """The nameplate MWh of ``sizing["e_mwh"]`` bought as reserve headroom
    (DC 06), or None when the spec carries none."""
    per = sizing.get("e_headroom_usable_mwh_per_string")
    if not backup.reserve_headroom_h or per is None:
        return None
    usable = float(sizing["e_usable_mwh_per_string"])
    return float(sizing["e_mwh"]) * float(per) / usable if usable > 0 else 0.0


# ── Assessment: sizing, the DtC proof per leg, the cost delta ───────────


def fleet_mw(n, island: dict | None) -> float:
    """The sidecar gensets' MW as the re-dispatch freezes them
    (``site_peak.genset_mw``)."""
    from services.adequacy.site_peak import genset_mw

    return float(sum(genset_mw(n, u) for u in genset_units(n, island)))


def genset_fleets(
    n,
    island: dict | None,
    critical_peak_mw: float,
    unit_mw: float,
    redundancy: RedundancyTier,
) -> dict[str, Any]:
    """The genset fleets the cost legs price and the proofs dispatch (GK A 2,
    GK B K1). ``all_genset``: on a solved network the solved fleet (committed
    plus the candidates' ``p_nom_opt``); otherwise ``genset_fleet_mw`` on the
    critical peak, never under the committed fleet, its excess over the
    committed fleet set on the earliest-built extendable genset (none:
    ``unsized``). ``hybrid``: the committed fleet only, the candidates at 0."""
    units = genset_units(n, island)
    gen = n.generators
    cands = [u for u in units if bool(gen.at[u, "p_nom_extendable"])]
    committed = float(sum(float(gen.at[u, "p_nom"]) for u in units if u not in cands))
    zero = {c: 0.0 for c in cands}
    out = {
        "committed_mw": committed,
        "hybrid": {"mw": committed, "candidate_mw": zero},
        "unsized": None,
    }
    if n.is_solved:
        mw = fleet_mw(n, island)
        out["all_genset"] = {
            "mw": mw,
            "candidate_mw": None,
            "source": "the solved fleet (committed plus the candidates' p_nom_opt)",
        }
        return out
    sized = genset_fleet_mw(critical_peak_mw, unit_mw, redundancy)
    mw = max(sized, committed)
    need = mw - committed
    by_year = sorted(
        cands,
        key=lambda c: (
            float(gen.at[c, "build_year"]) if "build_year" in gen.columns else 0.0
        ),
    )
    if need > 1e-9 and not by_year:
        out["unsized"] = "the gensets to be built have no size yet"
    cand = dict(zero)
    if need > 1e-9 and by_year:
        cand[by_year[0]] = need
    src = (
        "redundant_units on the critical peak (as the strings)"
        if sized >= committed
        else "the committed fleet (larger than redundant_units on the critical peak)"
    )
    out["all_genset"] = {"mw": mw, "candidate_mw": cand, "source": src}
    return out


#: Critical unmet at or below this is served (MWh over the window).
SERVED_TOL_MWH = 1e-6


def _stamp(n, window: dict) -> dict:
    """``window`` with its first snapshot's time and investment period."""
    at = n.snapshots[window["start"]]
    window["first"] = str(at[1] if isinstance(at, tuple) else at)
    window["period"] = _period_of(n, window["start"])
    return window


def _period_of(n, i: int):
    at = n.snapshots[i]
    return int(at[0]) if isinstance(at, tuple) else "ALL"


def _with_fleet(n, candidate_mw: dict | None):
    """A copy of ``n`` with the extendable gensets at ``candidate_mw``."""
    nn = n.copy()
    for c, mw in (candidate_mw or {}).items():
        nn.generators.loc[c, "p_nom"] = mw
        if "p_nom_opt" in nn.generators.columns:
            nn.generators.loc[c, "p_nom_opt"] = mw
    return nn


def _in_service(n, island, redundancy, period, unit_mw):
    """``(MW of gensets running in period, the units out)``."""
    from services.adequacy.site_peak import genset_units_in_service, gensets_out

    # What can run in the window's period: a retired genset is no spare.
    running = sum(
        mw
        for mw, _g in genset_units_in_service(
            n, island, genset_units(n, island), period
        )
    )
    return running, gensets_out(
        n, island, redundancy, period=period, new_unit_mw=unit_mw
    )


def _proof_in_every_period(
    n,
    island,
    sizing,
    backup,
    critical,
    headline,
    *,
    candidate_mw=None,
    candidate_unit_mw=None,
    deadline: float = math.inf,
    **kw,
) -> dict[str, Any]:
    """``_proof`` on ``headline`` (the leg's window over all periods) and each
    of ``period_windows``; the worst is the result (a fail, then one that is
    not shown; the most unserved; then ``headline``, then the earliest), with
    its ``window`` and ``period``, and the rest under ``other_windows``, where
    ``no_critical_load`` marks a period with nothing to carry. A
    period too short for the outage is tried in no window: it is named in
    ``not_tried_note``, and the leg is not ``pass``. So is a period whose window
    had not started when ``deadline`` (``time.monotonic``) passed; ``headline``
    is always tried. A window with no critical load is not solved."""
    periods = _periods(n)
    fleet = _with_fleet(n, candidate_mw)
    in_service = {}
    for i, p in enumerate(periods.tolist()):
        if p not in in_service:
            running, out = _in_service(
                fleet, island, sizing["redundancy"], _period_of(n, i), candidate_unit_mw
            )
            in_service[p] = running - sum(out.mw.values())
    windows = period_windows(
        critical,
        n.snapshot_weightings["stores"].to_numpy(dtype=float),
        backup.autonomy_h,
        periods,
        in_service,
    )
    windows = [headline, *(w for w in windows if w["start"] != headline["start"])]
    proofs, late = [], []
    for i, window in enumerate(windows):
        if i and window["energy_mwh"] <= 0.0:
            proof = {
                "verdict": "pass",
                "window_unserved_mwh": 0.0,
                "window_first": window.get("first"),
            }
            proofs.append(
                {**proof, "window": window, "period": _period_of(n, window["start"])}
            )
            continue
        if i and time.monotonic() >= deadline:
            late.append(str(_period_of(n, window["start"])))
            continue
        _stamp(n, window)
        proof = _proof(
            n,
            island,
            sizing,
            backup,
            window,
            candidate_mw=candidate_mw,
            candidate_unit_mw=candidate_unit_mw,
            **kw,
        )
        proofs.append(
            {**proof, "window": window, "period": _period_of(n, window["start"])}
        )
    rank = {"fail": 2, "not_shown": 1, "pass": 0}
    worst = max(
        proofs,
        key=lambda r: (rank[r["verdict"]], r.get("window_unserved_mwh") or 0.0),
    )
    hours = n.snapshot_weightings["stores"].to_numpy(dtype=float)
    short = [
        str(_period_of(n, int(np.flatnonzero(periods == p)[0])))
        for p in dict.fromkeys(periods.tolist())
        if hours[periods == p].sum() < backup.autonomy_h - 1e-9
    ]
    result = dict(worst)
    notes = []
    if short:
        notes.append(
            f"Not tried: period{'s' if len(short) > 1 else ''} {', '.join(short)}, "
            f"because {'they have' if len(short) > 1 else 'it has'} fewer modelled "
            "hours than the outage."
        )
    if late:
        late = list(dict.fromkeys(late))
        notes.append(
            f"Not tried: {'windows of periods' if len(late) > 1 else 'a window of period'} "
            f"{', '.join(late)}, because the assessment reached its time limit."
        )
    if notes:
        note = " ".join(notes)
        result["not_tried_note"] = note
        if result["verdict"] == "pass":
            result["verdict"], result["reason"] = "not_shown", note
    return {
        **result,
        "other_windows": [
            {
                **{
                    k: r.get(k)
                    for k in (
                        "period",
                        "window_first",
                        "verdict",
                        "window_unserved_mwh",
                    )
                },
                "no_critical_load": r["window"]["energy_mwh"] <= 0.0,
            }
            for r in proofs
            if r is not worst
        ],
    }


def _proof(
    n,
    island: dict,
    sizing: dict,
    backup: BackupSpec,
    window: dict[str, Any],
    *,
    cfg,
    lock,
    stop_event,
    log_queue,
    energy_scale: float = 1.0,
    candidate_mw: dict[str, float] | None = None,
    candidate_unit_mw: float | None = None,
    unsized: str | None = None,
) -> dict[str, Any]:
    """The windowed DtC stress on a copy of ``n`` in ``sizing``'s mode with
    only the N strings and the gensets less their spare units in service (the
    redundant ones out: ``site_peak.gensets_out``), the strings' discharge
    open inside the window only. ``candidate_mw`` sets the extendable
    gensets' MW on the copy (``p_nom`` and ``p_nom_opt``: the fleet the cost
    leg prices, GK A 2) and ``candidate_unit_mw`` the unit they were sized in; ``unsized`` is ``not_shown`` with that reason. The
    result names the fleet, the units out and the MW in service. A critical unmet that
    cannot be read is ``not_shown``, never served."""
    from models.energy_hub import DtcConfig
    from services.adequacy.dtc import run_dtc_stress
    from services.adequacy.site_peak import genset_mw, genset_unit_mw, import_links

    nn = _with_fleet(n, candidate_mw)
    isl = apply_backup(
        nn,
        island,
        sizing,
        backup,
        in_service=sizing["strings_n"],
        energy_scale=energy_scale,
    )
    strings = [s for s in nn.storage_units.index if str(s).startswith(STRING_PREFIX)]
    s, k = window["start"], window["snapshots"]
    if strings:
        cols = nn.storage_units_t.p_max_pu.columns.get_indexer(strings)
        nn.storage_units_t.p_max_pu.iloc[s : s + k, cols] = 1.0
    crit = [c for c in critical_loads(isl) if c in nn.loads.index]
    links = import_links(nn)
    fleet = fleet_mw(nn, isl)
    period = _period_of(nn, s)
    running, out = _in_service(nn, isl, sizing["redundancy"], period, candidate_unit_mw)
    for g, mw in out.mw.items():
        left = genset_mw(nn, g) - mw
        if left <= 1e-9:  # a Generator of 0 MW does not pass the solve's validation
            nn.remove("Generator", g)
            continue
        nn.generators.loc[g, "p_nom"] = left
        if "p_nom_opt" in nn.generators.columns:
            nn.generators.loc[g, "p_nom_opt"] = left
    whole = [
        g
        for g in out.mw
        if candidate_unit_mw is None
        and bool(n.generators.at[g, "p_nom_extendable"])
        and genset_unit_mw(nn, isl, g) is None
    ]
    notes = [
        *out.notes,
        *(f"{g} has no unit size, so it counts as one genset." for g in whole),
    ]
    base = {
        "strings_in_service": sizing["strings_n"],
        "window_unserved_mwh": None,
        "on_grid_unserved_mwh": None,
        "table": None,
        "genset_fleet_mw": fleet,
        "genset_in_service_mw": running - sum(out.mw.values()),
        "gensets_out": [
            {"name": g, "mw": mw, "units": out.units[g]} for g, mw in out.mw.items()
        ],
        "gensets_out_rule": out.rule if running else None,
        "gensets_out_notes": notes,
        "window_first": window.get("first"),
    }
    if unsized:
        return {**base, "verdict": "not_shown", "reason": unsized}
    if not crit or not links:
        missing = (
            "no critical load is marked in this project's network"
            if not crit
            else "the network has no grid import link to cut for the outage"
        )
        return {**base, "verdict": "not_shown", "reason": missing}
    linked = link_gensets(nn, island, period)
    if linked:
        return {
            **base,
            "verdict": "not_shown",
            "reason": f"{_names(linked)} "
            + (
                "takes its fuel from a bus of the network, and this test cannot yet take "
                "such a genset out"
                if len(linked) == 1
                else "take their fuel from a bus of the network, and this test cannot yet "
                "take such gensets out"
            ),
        }
    uncounted = uncounted_plants(nn, island, period)
    if uncounted:
        return {
            **base,
            "verdict": "not_shown",
            "reason": f"{_names(uncounted)} can run through the outage, but the island settings "
            + (
                "do not list it as a genset, so this test does not count it. If it is a "
                "backup genset, add it"
                if len(uncounted) == 1
                else "do not list them as gensets, so this test does not count them. If they "
                "are backup gensets, add them"
            )
            + " to the project's island_config.json: under “units”, with “kind”: “genset”.",
        }
    dtc = DtcConfig(
        critical_load_ids=crit,
        islanding_contingencies=links,
        attribution="per_load",
        outage_start=s,
        outage_snapshots=k,
    )
    table = run_dtc_stress(
        nn, cfg, lock=lock, stop_event=stop_event, log_queue=log_queue, dtc=dtc
    )
    rows = table["contingencies"]
    solved = [r for r in rows if r.get("status") in ("ok", "optimal")]
    unread = [r for r in solved if r.get("critical_unserved_window_mwh") is None]
    if not rows or len(solved) < len(rows) or unread:
        why = (
            "an outage re-run did not solve"
            if len(solved) < len(rows) or not rows
            else "the outage re-run did not report the critical load's unserved energy"
        )
        return {**base, "verdict": "not_shown", "reason": why, "table": table}
    unmet = max(float(r["critical_unserved_window_mwh"]) for r in solved)
    outside = max(
        float(r.get("critical_unserved_outside_window_mwh") or 0.0) for r in solved
    )
    verdict = "pass" if unmet <= SERVED_TOL_MWH else "fail"
    reason = (
        f"critical load served through the {window['hours']:g} h islanded window"
        if verdict == "pass"
        else f"{unmet:.3g} MWh of critical load unserved in the {window['hours']:g} h window"
    )
    # Critical load the plan sheds on grid (outside the window): a campus
    # whose gensets also cover its peak above the import sheds it without them.
    return {
        **base,
        "verdict": verdict,
        "reason": reason,
        "window_unserved_mwh": unmet,
        "on_grid_unserved_mwh": outside,
        "table": table,
    }


def assess(
    n,
    island: dict,
    spec,
    *,
    years: int,
    prices: dict[str, Any],
    rate: float | None = None,
    inflation: float | None = None,
    rate_is_real: bool = False,
    rate_note: str | None = None,
    rate_assumed: bool = False,
    cfg=None,
    lock=None,
    stop_event=None,
    log_queue=None,
) -> dict[str, Any]:
    """Size ``spec.backup`` on ``n`` (a campus in genset form: the sidecar's
    gensets in it, no strings), prove the genset baseline and the chosen
    mode on the windowed DtC stress, and price the mode against gensets."""
    import queue
    import threading

    from models.flex_archetypes import GensetSpec
    from services.adequacy.site_peak import firm_genset_mw, genset_unit_mw

    if any(str(s).startswith(STRING_PREFIX) for s in n.storage_units.index):
        raise DcBackupError(
            "backup: the network already carries backup strings; assess a "
            "campus in genset form",
            "backup.mode",
        )
    backup = spec.backup
    critical, off_note = critical_in_service(n, island)
    g, g_rule = firm_genset_mw(n, island, spec.redundancy)
    sizing = size_bess(
        critical,
        firm_genset_mw=g,
        backup=backup,
        redundancy=spec.redundancy,
        years=years,
    )
    sizing["firm_genset_rule"] = g_rule
    sizing["notes"] += off_note
    # GK A 4: the genset and bess legs carry the whole critical load; the
    # hybrid strings carry only (P_c − g)⁺, so their window is the largest
    # shortfall energy. Both are reported.
    windows = {"critical": network_window(n, critical, backup.autonomy_h)}
    if backup.mode == "hybrid":
        windows["shortfall"] = network_window(
            n,
            np.clip(critical - sizing["firm_genset_mw"], 0.0, None),
            backup.autonomy_h,
        )
    window = windows.get("shortfall", windows["critical"])
    run = {
        "cfg": cfg,
        "lock": lock or threading.Lock(),
        "stop_event": stop_event or threading.Event(),
        "log_queue": log_queue or queue.SimpleQueue(),
        "deadline": time.monotonic() + ASSESS_TIME_LIMIT_S,
    }
    gens = genset_units(n, island)
    unit = (
        max(
            (
                genset_unit_mw(n, island, u) or float(n.generators.at[u, "p_nom"])
                for u in gens
                if not bool(n.generators.at[u, "p_nom_extendable"])
            ),
            default=0.0,
        )
        or backup.string_mw
    )
    fleets = genset_fleets(n, island, sizing["critical_peak_mw"], unit, spec.redundancy)
    genset_sizing = size_bess(
        critical,
        firm_genset_mw=g,
        backup=backup.model_copy(update={"mode": "genset"}),
        redundancy=spec.redundancy,
        years=years,
    )
    proofs = {
        "genset": _proof_in_every_period(
            n,
            island,
            genset_sizing,
            backup,
            critical,
            windows["critical"],
            candidate_mw=fleets["all_genset"]["candidate_mw"],
            candidate_unit_mw=None if n.is_solved else unit,
            unsized=fleets["unsized"],
            **run,
        )
    }
    if backup.mode != "genset":
        hold = fleets["hybrid"]["candidate_mw"] if backup.mode == "hybrid" else None
        proofs[backup.mode] = _proof_in_every_period(
            n, island, sizing, backup, critical, window, candidate_mw=hold, **run
        )
    from services.dc_load_inputs import critical_shortfall

    short = critical_shortfall(spec)
    if short:  # E6-04: what a too small critical load survives proves nothing
        proofs = {
            leg: {
                **p,
                "verdict": "not_shown",
                "reason": critical_load_gate.with_next(short),
            }
            if p["verdict"] == "pass"
            else p
            for leg, p in proofs.items()
        }
    gspec = spec.gensets[0] if spec.gensets else GensetSpec()
    capped = gspec.run_hours_cap_per_year is not None
    run_h = gspec.run_hours_cap_per_year if capped else backup.genset_run_hours_per_year
    # GK B K4: the spec's heat rate, else the pack's gas-genset efficiency
    # (the template prices gas gensets), else the assumed spec default.
    if spec.gensets:
        heat, heat_src, heat_assumed = (
            gspec.heat_rate_mwh_fuel_per_mwh_el,
            SOURCES["heat_rate_mwh_fuel_per_mwh_el"],
            False,
        )
    elif prices.get(EFFICIENCY_KEY):
        eff = float(prices[EFFICIENCY_KEY])
        heat, heat_assumed = 1.0 / eff, False
        heat_src = (
            f"1 / {EFFICIENCY_KEY} {eff:g} ({prices.get('source') or 'defaults pack'})"
        )
    else:
        heat, heat_src, heat_assumed = (
            gspec.heat_rate_mwh_fuel_per_mwh_el,
            SOURCES["heat_rate_default"],
            True,
        )
    fleet = fleet_fuel_curve(n, gens, heat, backup.fuel_price_per_mwh_fuel)
    cost = backup_cost_delta(
        sizing,
        backup,
        genset_mw=fleets["all_genset"]["mw"],
        heat_rate=heat,
        run_hours_per_year=run_h,
        years=years,
        prices=prices,
        rate=rate,
        inflation=inflation,
        run_hours_assumed=not capped,
        heat_rate_assumed=heat_assumed,
        heat_rate_source=heat_src,
        rate_is_real=rate_is_real,
        rate_note=rate_note,
        rate_assumed=rate_assumed,
        kept_genset_mw=fleets["hybrid"]["mw"],
        genset_mw_source=fleets["all_genset"]["source"],
        fuel_curve_fleet=fleet,
    )
    cost["genset_unit_mw"] = unit
    if fleet is not None:
        # homer-parity 02c: the backup NPV prices fuel from the gensets' curves, as the solve does. The machine
        # keys (GK B D3); the note below is the words. The NPV is still off the LP and never summed into opex.
        cost["fuel_curve_priced"] = fleet["curved"]
        cost["fuel_heat_rate_priced"] = fleet["heat_rate_gensets"]
        cost["notes"].append(
            f"Fuel curve used here: fuel is priced from {fleet['rule']} "
            f"(the curve on {', '.join(fleet['curved'])})"
        )
    return {
        "mode": backup.mode,
        "sizing": sizing,
        "window": proofs[backup.mode]["window"],
        "windows": windows,
        "proofs": proofs,
        "verdict": proofs[backup.mode]["verdict"],
        "cost": cost,
        "notes": [
            "outage_window_soc_is_perfect_foresight: the strings' charge entering "
            "the window is the re-dispatch's choice (they hold it outside)",
            "ride_through_seconds_in_energy_only",
        ],
    }


# ── The project: stored setting and assessment ──────────────────────────


from services.template_marker import MARKER_FILE as META_FILE  # noqa: E402, F401 - the name callers use

DC_TEMPLATES = ("eh_datacenter", "eh_datacenter_staged")


def _meta(project_dir) -> dict:
    """The project's template metadata; a sensitivity case's is its base's
    (UM07-KIND-1)."""
    from services.template_marker import read_marker

    meta = read_marker(project_dir)
    if not isinstance(meta, dict):
        raise DcBackupError(
            "backup: the project has no Energy Hub template metadata", "project"
        )
    return meta


def project_spec(project_dir, tpl) -> tuple[str, Any, Any]:
    """``(template id, DataCentreLoadSpec, Planning | None)`` of a data-centre
    project created with a ``dc_load`` body; ``DcBackupError`` otherwise."""
    from models.flex_archetypes import DataCentreLoadSpec

    meta = _meta(project_dir)
    tid = meta.get("id")
    block = meta.get("dc_load") if isinstance(meta.get("dc_load"), dict) else {}
    raw = block.get("spec")
    if tid not in DC_TEMPLATES or not isinstance(raw, dict):
        raise DcBackupError(
            "backup: only a data-centre project created with a dc_load spec "
            "has a backup setting",
            "dc_load",
        )
    plan = meta.get("planning")
    # GK A (59) Q1, per GK A (48) G4-2: only an absent planning entry reads as no
    # planning; one that is present but unreadable is refused (`_planning`).
    planning = None if plan is None else _planning(tpl, plan)
    return tid, DataCentreLoadSpec.model_validate(raw), planning


def _planning(tpl, plan):
    """The project's ``Planning``; a malformed block is the spec's own refusal
    (DC chain 19, GK A (58) B1), naming the field, never a Python class name
    (GK A (59)). A year is an int or an integral float (2030.0), never a bool
    (GK A (48)), a fraction or a string (P1); periods increase and the end year
    is not before the last period (P2). The log carries the field, the kind and
    the offending value only (P3)."""

    def refuse(words: str, field: str, value) -> DcBackupError:
        _log.info("planning.%s refused: %s %.80r", field, type(value).__name__, value)
        return DcBackupError(
            f"Planning: {words}.",
            "planning",
        )

    def whole(field: str, value, words: str) -> int:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise refuse(words, field, value)
        # A fraction, nan or inf is not a year (`is_integer` is False for each).
        if isinstance(value, float) and not value.is_integer():
            raise refuse(words, field, value)
        return int(value)

    if not isinstance(plan, dict):
        raise refuse("the project's planning is not a table", "planning", plan)
    if not plan.get("periods"):
        raise refuse(
            "the project's planning has no periods", "periods", plan.get("periods")
        )
    if "end_year" not in plan:
        raise refuse("the project's planning has no end year", "end_year", None)
    periods = plan["periods"]
    if not isinstance(periods, (list, tuple)):
        raise refuse("the periods must be a list of whole years", "periods", periods)
    years = tuple(
        whole("periods", y, "the periods must be whole years") for y in periods
    )
    end_year = whole("end_year", plan["end_year"], "the end year must be a whole year")
    if any(b <= a for a, b in zip(years, years[1:])):
        raise refuse("the periods must be increasing years", "periods", periods)
    if end_year < years[-1]:
        raise refuse(
            "the end year must not be before the last period", "end_year", end_year
        )
    return tpl.Planning(years, end_year)


def project_bess_sizing(
    n, island: dict, tid: str, spec, planning, tpl
) -> dict[str, Any]:
    """``size_bess`` of a saved data-centre project's backup (``project_spec``'s
    ``tid``, ``spec`` and ``planning``) on ``n``: its named critical load, its
    firm genset fleet and the planning horizon (the template's native one when
    the project stores none). The one call ``reserve_products`` and the BESS
    table's stage 4 (``bess_stage4_inputs``) both make; ``DcBackupError`` as
    ``size_bess`` refuses."""
    from services.adequacy.site_peak import firm_genset_mw

    plan = planning or tpl.NATIVE_PLANNING[tid]
    critical, off_note = critical_in_service(n, island)
    sizing = size_bess(
        critical,
        firm_genset_mw=firm_genset_mw(n, island, spec.redundancy)[0],
        backup=spec.backup,
        redundancy=spec.redundancy,
        years=plan.analysis_years,
    )
    sizing["notes"] += off_note
    return sizing


def save_backup(project_dir, tpl, backup: dict) -> dict:
    """Store ``backup`` as the project's ``dc_load.spec.backup`` after the
    create body's own checks (``dc_load_spec``: the BackupSpec validators,
    the site-peak refusal in the new mode). Writes ``eh_template.json``
    only; the saved network is never touched (the setting is read by
    ``assess`` and nothing at solve time). Returns the stored backup."""
    from services.dc_assumed import drop_changed, stored_list
    from services.dc_load_profile import DcLoadError

    tid, spec, planning = project_spec(project_dir, tpl)
    if not isinstance(backup, dict):
        raise DcBackupError("backup: must be an object", "backup")
    raw = {**spec.model_dump(mode="json"), "backup": backup}
    try:
        checked = tpl.dc_load_spec(tid, raw, planning)
    except DcLoadError as exc:
        raise DcBackupError(str(exc), exc.field) from None
    from services.template_marker import write_lock

    try:
        # Read and write under the marker's lock, so an undo's restore
        # (growth_placeholders.restore_meta) never writes over it.
        with write_lock(project_dir):
            meta = _meta(project_dir)
            # Only what was set is stored, so a default reloads as assumed.
            meta["dc_load"]["spec"]["backup"] = checked.backup.model_dump(
                mode="json", exclude_unset=True
            )
            stored = stored_list(meta["dc_load"])
            # te 20 S2: a stated backup mode is no longer the template's.
            if stored is not None:
                meta["dc_load"]["assumed"] = drop_changed(stored, {"backup": backup})
            _write_meta(project_dir, meta)
    except TimeoutError:
        raise DcBackupBusy(
            "backup: the project's template metadata is busy; try again"
        ) from None
    return meta["dc_load"]["spec"]["backup"]


def _write_meta(project_dir, meta: dict) -> None:
    """Write the project's own marker: on a sensitivity case, its own copy,
    never its base's."""
    from services.atomic_io import atomic_write_text
    from services.template_marker import own_path

    atomic_write_text(
        own_path(project_dir), json.dumps(meta, indent=2, sort_keys=True) + "\n"
    )


#: The Backup mode words the create form and the Backup section show
#: (frontend ``MODE_LABEL``), for the refusals a user reads.
MODE_WORD = {"genset": "Gensets", "bess": "Batteries", "hybrid": "Hybrid"}


def mode_word(mode: str) -> str:
    """The mode as the form names it; an unknown stored mode as it is stored."""
    return MODE_WORD.get(mode, mode)


#: The sidecar requirements ``apply_backup`` rewrites, by the mode it applied:
#: a Batteries campus loses the gensets' N+k, fuel and join scenarios too.
_BACKUP_REQUIREMENTS = {
    "bess": ("genset_redundancy_n", "fuel_autonomy_h", "scenarios", "sustained_h"),
    "hybrid": ("sustained_h",),
}


def built_strings(n, island: dict | None) -> list[str]:
    """The backup strings ``apply_backup`` put in a built campus, by provenance:
    StorageUnits the sidecar lists as ride-through storage with a ``bess`` unit,
    named with the string prefix as a cross-check (GK A G2). A user StorageUnit
    that only shares the prefix is not one."""
    req = (island or {}).get("requirements") or {}
    units = (island or {}).get("units") or {}
    return [
        u
        for u in req.get("ride_through_storage") or []
        if u in n.storage_units.index
        and str(u).startswith(STRING_PREFIX)
        and (units.get(u) or {}).get("kind") == "bess"
    ]


def genset_form(n, island: dict, built: str, genset_n, genset_island: dict):
    """The campus a project built with ``built`` backup ("bess" or "hybrid")
    would be in genset form, for the assessment only (DC grid-readiness
    walkthrough 01; GK A G1-G8). Works on copies: ``n`` and ``island`` are
    left as they are.

    The built strings are removed (network and sidecar). For ``bess`` the
    gensets ``apply_backup`` removed come back from ``genset_n`` /
    ``genset_island``, the example's genset-form campus built today for the
    project's stored spec, with their sidecar units and requirements; for
    ``hybrid`` the gensets stayed and only ``sustained_h`` comes back. Every
    other component and sidecar entry is the project's own. Returns
    ``(n', island', notes, built_strings)``; a restored genset whose name the
    project already uses is refused, never merged (G5). A project whose
    sidecar lists no built string (one created before the create wrote its
    own sidecar) is refused: its strings cannot be told from a user's.

    The edited-load note is for ``bess`` only: there the gensets are the
    example's, sized for the spec; a ``hybrid`` project keeps its own gensets,
    so none is restored from the spec."""
    strings = built_strings(n, island)
    if not strings:
        raise DcBackupError(
            f"backup: this project was created with {mode_word(built)} backup, but its saved "
            "sidecar does not list the battery strings, so the assessment cannot "
            "tell them from your own storage. Create the project again to assess it",
            "backup.mode",
        )
    built_mw = sum(float(n.storage_units.at[s, "p_nom"]) for s in strings)
    built_mwh = sum(
        float(n.storage_units.at[s, "p_nom"])
        * float(n.storage_units.at[s, "max_hours"])
        for s in strings
    )
    m = n.copy()
    for s in strings:
        m.remove("StorageUnit", s)
    out = copy.deepcopy(island)
    units, req = out.setdefault("units", {}), out.setdefault("requirements", {})
    for s in strings:
        units.pop(s, None)
    req["ride_through_storage"] = [
        u for u in req.get("ride_through_storage") or [] if u not in strings
    ]
    notes = []
    g_units = (genset_island or {}).get("units") or {}
    g_req = (genset_island or {}).get("requirements") or {}
    if built == "bess":
        names = [u for u, d in g_units.items() if d.get("kind") == "genset"]
        taken = [u for u in names if u in units or u in m.generators.index]
        if taken:
            raise DcBackupError(
                "backup: the example's gensets cannot be restored for the assessment: "
                f"the project already has {', '.join(sorted(taken))}",
                "backup.mode",
            )
        if not m.snapshots.equals(genset_n.snapshots):
            raise DcBackupError(
                "backup: the project's time steps differ from the example's, so its "
                "gensets cannot be restored for the assessment",
                "backup.mode",
            )
        gens = [u for u in names if u in genset_n.generators.index]
        if gens:
            m.add(
                "Generator",
                gens,
                **{
                    c: genset_n.generators.loc[gens, c]
                    for c in genset_n.generators.columns
                    if c in m.generators.columns or c in ("bus", "carrier")
                },
            )
            for attr, frame in genset_n.generators_t.items():
                cols = [g for g in gens if g in frame.columns]
                if cols:
                    m.generators_t[attr] = m.generators_t[attr].join(frame[cols])
        for u in names:
            units[u] = copy.deepcopy(g_units[u])
        notes.append(
            "The gensets are the example's genset fleet for this project's spec, as the "
            "example builds it today, restored for the assessment only; the saved project "
            "is not changed."
        )
        from services.adequacy.site_peak import named_load

        crit = [c for c in critical_loads(out) if c in genset_n.loads.index]
        mine, theirs = named_load(m, crit), named_load(genset_n, crit)
        if crit and abs(float(mine.max()) - float(theirs.max())) > 0.005 * float(
            theirs.max()
        ):
            notes.append(
                f"The project's critical peak ({float(mine.max()):.4g} MW) differs from the "
                f"spec's ({float(theirs.max()):.4g} MW): the restored gensets are sized for "
                "the spec, not the edited load."
            )
    for key in _BACKUP_REQUIREMENTS.get(built, ()):
        if key in g_req:
            req[key] = copy.deepcopy(g_req[key])
        else:
            req.pop(key, None)
    if strings:
        notes.append(
            f"The project's {len(strings)} built strings ({built_mw:.4g} MW, "
            f"{built_mwh:.4g} MWh) are not assessed as built: the assessment sizes the "
            "strings again from the spec."
        )
    return m, out, notes, strings


#: The refusal for a project built with a backup mode the assessment cannot
#: put back in genset form (Batteries and Hybrid can: walkthrough 01).
NOT_GENSET_FORM = (
    "backup: this project was created with {mode} backup, which the assessment "
    "cannot put back in genset form"
)


def assess_project(project_dir, tpl, mode: str | None = None) -> dict[str, Any]:
    """``_assess_project``, one at a time for each project: ``DcBackupBusy`` while one runs."""
    key = str(pathlib.Path(project_dir).resolve())
    with _ASSESSING_LOCK:
        if key in _ASSESSING:
            raise DcBackupBusy(
                "backup: an assessment of this project is already running; wait for it to finish"
            )
        _ASSESSING.add(key)
    try:
        return _assess_project(project_dir, tpl, mode)
    finally:
        with _ASSESSING_LOCK:
            _ASSESSING.discard(key)


def _assess_project(project_dir, tpl, mode: str | None = None) -> dict[str, Any]:
    """``assess`` on a private copy of the project's saved network and island
    sidecar, in ``mode`` (None: the stored setting). The solver config is
    read through ``routers.projects._solver_config_from_dict``; the solves
    run ``run_dtc_stress`` → ``run_simulation`` → ``build_lp_chain`` under
    ``PyPSAService.solving_context`` on a private context. Reads only:
    network.nc and eh_template.json are left byte for byte."""
    import pypsa

    from routers.projects import _solver_config_from_dict
    from services.adequacy.island_config import ContractError, validate
    from services.project_context import ProjectContext
    from services.pypsa_service import PyPSAService
    from services.solver.earlier_results import drop_a_plan_with_gaps

    d = pathlib.Path(project_dir)
    tid, spec, planning = project_spec(d, tpl)
    built = (_meta(d).get("dc_load") or {}).get("network_backup_mode")
    if built and built not in _BACKUP_REQUIREMENTS:
        raise DcBackupError(
            NOT_GENSET_FORM.format(mode=mode_word(built)), "backup.mode"
        )
    if mode is not None:
        try:
            spec = spec.model_copy(
                update={
                    "backup": BackupSpec.model_validate(
                        {
                            **spec.backup.model_dump(mode="json", exclude_unset=True),
                            "mode": mode,
                        }
                    )
                }
            )
        except ValueError as exc:
            raise DcBackupError(f"backup.mode: {exc}", "backup.mode") from None
    # Validate for the contract, but hand ``assess`` the raw sidecar: the
    # sidecar readers (``site_peak.firm_genset_mw``) read its raw keys, as
    # ``peak_check`` does (GK A 1: validated output reads N+1 as N).
    try:
        island = json.loads((d / "island_config.json").read_text())
        validate(island)
    except (OSError, ValueError, ContractError) as exc:
        raise DcBackupError(
            f"backup: the project's island sidecar cannot be read ({exc})",
            "island_config",
        ) from None
    nc = d / "network.nc"
    if not nc.exists():
        raise DcBackupError("backup: the project has no saved network", "network")
    n = pypsa.Network()
    with PyPSAService.get_netcdf_io_lock():
        n.import_from_netcdf(str(nc))
    drop_a_plan_with_gaps(n)  # its sizes are none either (E1-62)
    notes: list[str] = []
    if built in _BACKUP_REQUIREMENTS:
        # Created with the strings: assessed in genset form, on copies (walkthrough 01).
        gspec = spec.model_copy(
            update={"backup": spec.backup.model_copy(update={"mode": "genset"})}
        )
        n_g = (
            tpl.BUILDERS[tid](load_spec=gspec)
            if planning is None
            else tpl.BUILDERS[tid](load_spec=gspec, planning=planning)
        )
        n, island, notes, _strings = genset_form(
            n, island, built, n_g, tpl.island_config(tid, planning, load_spec=gspec)
        )
    cfg_path = d / "solver_config.json"
    try:
        cfg = _solver_config_from_dict(
            json.loads(cfg_path.read_text()) if cfg_path.exists() else {}
        )
    except (TypeError, ValueError) as exc:
        raise DcBackupError(
            f"solver_config: the project's saved solver settings cannot be "
            f"used ({exc})",
            "solver_config",
        ) from None
    plan = planning or tpl.NATIVE_PLANNING[tid]
    prices = pack_prices(tpl.TEMPLATE_PACK_VERSION)
    with PyPSAService.solving_context(ProjectContext(network=n)):
        out = assess(
            n,
            island,
            spec,
            years=plan.analysis_years,
            prices=prices,
            cfg=cfg,
            lock=PyPSAService.get_lock(),
            **finance_rate(
                getattr(cfg, "finance", None), getattr(cfg, "finance_assumed", None)
            ),
        )
    return {
        **out,
        "basis": _basis(nc),
        "built": {"mode": built or "genset", "notes": notes},
    }


#: What the assessment's re-dispatch does not reproduce from a normal solve
#: (``dtc.run_dtc_stress``), named in the result (GK A condition 7).
NOT_REPRODUCED = (
    "extendable capacity is frozen at its solved size (the nameplate on an unsolved network)",
    "the cap on unserved energy, the zone multiple and the reserve margin are left out of "
    "the outage re-run",
)


def _basis(nc: pathlib.Path) -> dict[str, Any]:
    """Which saved network the assessment read: its save time and a digest,
    and the pre-solve steps it does not reproduce."""
    import hashlib
    from datetime import datetime

    data = nc.read_bytes()
    return {
        "network_saved_at": datetime.fromtimestamp(nc.stat().st_mtime, UTC).isoformat(),
        "network_sha256": hashlib.sha256(data).hexdigest()[:12],
        "not_reproduced": list(NOT_REPRODUCED),
    }
