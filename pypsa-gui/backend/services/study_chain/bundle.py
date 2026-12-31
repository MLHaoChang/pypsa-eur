"""
The scenario bundle (DC chain 31, spec §2.3, owner decision DC-CHAIN-D7).

A scenario is a fork of the base DC project: a child project row made by
``services/study/forks.py::create_bundle_fork``. Three forks make a bundle:
by default one per stress-bundle member (best, average, worst, issue 11),
else three the user names. Each fork runs the chain on its own copy of the
network, and a comparison reads each fork's own planning record
(``option_ranking.bundle_figures``).

**One ledger.** A fork holds no template marker of its own: it reads the
base's through its parent (``template_marker._scenario_parent_dir``, keyed
on ``owner_bundle_base``). A ledger edit on the base is therefore an edit
every fork sees, and a stage record that pinned the old row reads
out of date. That is ``record.evaluate``'s own rule, with nothing copied.

**Overrides.** A fork's ``metadata.json["scenario_overrides"]`` holds only the
scenario keys (``OVERRIDE_KEYS``). ``effective_ledger`` adds each override as
a ledger row keyed ``scenario/<key>``, replacing any base row of that key, so
a base edit never changes a fork's own override. The chain reads the
effective ledger (``study_chain._ledger``), so changing an override marks
that fork, and only that fork, out of date.

**Applied at run time only.** ``apply_overrides`` changes a private copy of
the fork's saved network just before its solve. The saved network is never
changed, so the planning record pins the saved network's fingerprint, the
same one an opened fork reads (GK A C3).

- ``load_growth`` scales every load's ``p_set``, static and time-varying.
- ``fuel_price`` scales the fuel cost of generators on a fuel carrier (a
  carrier with ``co2_emissions > 0``) that supply a fuel bus or burn the
  fuel (``efficiency`` below 1, or a fuel curve); an emitting supply onto a
  non-fuel bus at efficiency 1 keeps its price and is named in the run notes ("no fuel path identified"). A generator with a fuel curve has its
  ``fuel_price`` scaled, and the solve staging derives the cost columns from
  it (``services/fuel_curve.py``). For one without a curve, ``marginal_cost``
  (static and time-varying) is scaled as a whole, since PyPSA keeps fuel and
  O&M as one number there, and the run notes say so. A Link fed from a fuel
  bus is scaled only when no fuel generator on that bus prices the fuel;
  otherwise its cost is O&M and is left alone. A Store or StorageUnit on a
  fuel carrier is listed as not scaled.
- ``stress_member`` applies that member's stressed days (``stress_bundle``)
  to the hours they stand for. On a multi-period network the bundle is built
  once per investment period, and each period's member is applied to that
  period's hours only (DC coherence C#01). Each stressed entry of the member's time base
  names a start and a number of days. The class-C scenario's own mutation
  (``stress._parametric_mutate``) is applied to a copy, and its changed
  values are copied back for those hours only, inside the entry's month.
- ``availability_target`` is not applied to the network, so it never enters
  the network fingerprint (GK A (41)). The RAM stage reads it (DC chain 17):
  it sets the firm floor that planning holds, so it moves the result.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping
from typing import Any

import pandas as pd

#: The base project's bundle index (``read_index``).
META_KEY = "scenario_bundle"
#: A fork's own scenario values.
OVERRIDES_KEY = "scenario_overrides"
SCHEMA_VERSION = 1
FORK_COUNT = 3
LEDGER_PREFIX = "scenario/"

STRESS_MEMBER = "stress_member"
LOAD_GROWTH = "load_growth"
FUEL_PRICE = "fuel_price"
AVAILABILITY_TARGET = "availability_target"
OVERRIDE_KEYS = (STRESS_MEMBER, LOAD_GROWTH, FUEL_PRICE, AVAILABILITY_TARGET)
#: The mix comparison (DC chain 21) runs its forks on this module's lifecycle
#: under its own index key. Its forks hold one override, the candidate mix
#: (``services/study_chain/mix.py``), which a scenario bundle never accepts.
MIX_META_KEY = "mix_comparison"
CANDIDATE_MIX = "candidate_mix"
#: Every key a fork's override block may hold when it is READ, by family
#: (GK A A5): a scenario-bundle fork never reads a candidate mix, as on master.
SCENARIO_READ_KEYS = OVERRIDE_KEYS
MIX_READ_KEYS = (CANDIDATE_MIX,)
READ_KEYS = SCENARIO_READ_KEYS + MIX_READ_KEYS
#: The index noun per index key, for the index's own problems.
_INDEX_NOUN = {META_KEY: "scenario bundle", MIX_META_KEY: "mix comparison"}

#: Inclusive bounds of the numeric overrides. The two factors multiply the
#: base's values; the availability target is a fraction of the hours.
BOUNDS: dict[str, tuple[float, float]] = {
    LOAD_GROWTH: (0.5, 3.0),
    FUEL_PRICE: (0.1, 10.0),
    AVAILABILITY_TARGET: (0.9, 0.999999),
}
_LABELS = {
    STRESS_MEMBER: ("Scenario stress member", None),
    LOAD_GROWTH: ("Scenario load growth factor", "factor"),
    FUEL_PRICE: ("Scenario fuel price factor", "factor"),
    AVAILABILITY_TARGET: ("Scenario availability target", "fraction"),
    CANDIDATE_MIX: ("Candidate mix", None),
}


class BundleError(ValueError):
    """A refused bundle request: ``code`` is the error kind, ``status`` its HTTP code."""

    def __init__(self, code: str, message: str, status: int = 422):
        super().__init__(message)
        self.code, self.message, self.status = code, message, status


# ── overrides ─────────────────────────────────────────────────────────────


def override_problems(
    raw: Any, members: Iterable[str] | None, keys: tuple[str, ...] = OVERRIDE_KEYS
) -> list[str]:
    """Every reason ``raw`` is not a valid override block, in key order.
    ``members`` are the base bundle's member ids; None when they cannot be
    read, which refuses any ``stress_member``. ``keys`` are the keys allowed
    (``READ_KEYS`` when a stored block is read)."""
    if not isinstance(raw, Mapping):
        return ["the overrides must be an object"]
    problems = [
        f"unknown override '{k}' (allowed: {', '.join(keys)})"
        for k in sorted(map(str, raw))
        if k not in keys
    ]
    if STRESS_MEMBER in raw:
        member = raw[STRESS_MEMBER]
        known = list(members) if members is not None else None
        if not isinstance(member, str):
            problems.append("stress_member must be a member id")
        elif known is None:
            problems.append(
                "stress_member cannot be checked: the stress bundle cannot be read"
            )
        elif member not in known:
            problems.append(
                f"stress_member '{member}' is not a member of the stress bundle "
                f"({', '.join(known) or 'none'})"
            )
    for key, (lo, hi) in BOUNDS.items():
        if key not in raw:
            continue
        v = raw[key]
        if (
            isinstance(v, bool)
            or not isinstance(v, (int, float))
            or not math.isfinite(v)
        ):
            problems.append(f"{key} must be a finite number")
        elif not lo <= v <= hi:
            problems.append(f"{key} must be between {lo:g} and {hi:g}, not {v:g}")
    if CANDIDATE_MIX in raw and CANDIDATE_MIX in keys:
        from services.study_chain import mix as M

        problems += M.mix_problems(raw[CANDIDATE_MIX])
    return problems


def validate_overrides(raw: Any, members: Iterable[str] | None) -> dict:
    """The override block, ordered as ``OVERRIDE_KEYS``. Raises BundleError
    naming every problem at once."""
    problems = override_problems(raw, members)
    if problems:
        raise BundleError("scenario_overrides_invalid", "; ".join(problems))
    return {k: raw[k] for k in OVERRIDE_KEYS if k in raw}


def read_overrides(
    project_dir, keys: tuple[str, ...] = READ_KEYS
) -> tuple[dict | None, str | None]:
    """(overrides, problem) of a project. ``({}, None)`` for a project that is
    not a bundle fork. ``keys``: the keys the reading family accepts
    (``SCENARIO_READ_KEYS``, ``MIX_READ_KEYS``); the default, both, is for
    reads that do not apply the block (the ledger). A block that is there but invalid is a named problem,
    never read as no overrides (MARKER-UNREADABLE-1). The member is checked
    when the block is written, not here: a member a later sidecar edit
    removed is a run-time refusal, and the ledger still reads it."""
    from services import project_meta

    raw, problem = project_meta.read_key_checked(project_dir, OVERRIDES_KEY)
    if problem:
        return None, problem
    if raw is None:
        return {}, None
    found = [
        p
        for p in override_problems(raw, None, keys)
        if not p.startswith("stress_member cannot")
    ]
    if found:
        return None, "the scenario overrides cannot be read: " + "; ".join(found)
    return {k: raw[k] for k in keys if k in raw}, None


def override_rows(overrides: Mapping[str, Any]) -> list[dict]:
    """The overrides as ledger rows, one per key, keyed ``scenario/<key>``."""
    rows = []
    for key in READ_KEYS:
        if key not in overrides:
            continue
        item, unit = _LABELS[key]
        row = {
            "key": LEDGER_PREFIX + key,
            "item": item,
            "value": overrides[key],
            "source": "scenario override",
            "provenance": "user",
        }
        if unit:
            row["unit"] = unit
        rows.append(row)
    return rows


def effective_ledger(base_ledger: Iterable[Any], overrides: Mapping[str, Any]) -> list:
    """The base ledger with each override row in place of a base row of the
    same key (never beside it), and the rest appended in key order."""
    rows = override_rows(overrides)
    by_key = {r["key"]: r for r in rows}
    out, placed = [], set()
    for row in base_ledger or []:
        key = row.get("key") if isinstance(row, Mapping) else None
        if key in by_key:
            if key not in placed:
                out.append(by_key[key])
                placed.add(key)
            continue
        out.append(row)
    out.extend(r for r in rows if r["key"] not in placed)
    return out


#: A multi-period fork's member: ``{BY_PERIOD: {period: member}}``.
BY_PERIOD = "by_period"

#: What to do when the stress bundle refuses the network's time base.
BUNDLE_NEXT_ACTION = (
    "Load a full-year time base, or name the three futures by load growth "
    "or fuel price instead."
)
#: What to do when the stress settings themselves cannot be read.
SETTINGS_NEXT_ACTION = (
    "Correct the stress scenarios or the bundle settings in Scenarios."
)


def bundle_refusal(exc: Exception) -> str:
    """One sentence naming why the stress bundle cannot be built and what to
    do next (DC coherence C#01; GK A C1-2, C1-3). It names the condition that
    failed, and the investment period when one is at fault, so a user with a
    nearly full year knows what to fix; it never reads "internal error"."""
    from services.adequacy.stress import StressValidationError

    detail = str(exc).strip().rstrip(".")
    detail = detail.replace("stress bundle: ", "")
    if isinstance(exc, StressValidationError):
        return (
            f"The stress futures cannot be built: the stress settings cannot be "
            f"used ({detail}). {SETTINGS_NEXT_ACTION}"
        )
    where = " in each investment period" if detail.startswith("period ") else ""
    return (
        f"The stress futures need whole days covering a whole calendar year"
        f"{where}, and this project's time base fails that ({detail}). "
        f"{BUNDLE_NEXT_ACTION}"
    )


def basis_assumption(periods: Iterable) -> dict:
    """The stage-record line stating which year the stress members were
    drawn from on a multi-period network (GK A C1-4)."""
    names = ", ".join(str(p) for p in periods)
    return {
        "item": "Stress bundle basis",
        "provenance": "assumed",
        "moves_result": True,
        "value": f"one set per investment period ({names})",
        "source": "stress bundle",
    }


#: The ledger row that pins what a fork's stress member is built from.
STRESS_INPUTS = LEDGER_PREFIX + "stress_inputs"


def stress_inputs_row(project_dir) -> tuple[dict | None, str | None]:
    """(row, problem): the ledger row pinning a stress member's inputs (GK A C3).

    A member is built (``stress_bundle.bundle_for_project``) from the fork's
    network and its stress sidecar: the scenarios and the bundle settings.
    The planning record already pins the network, so the row carries a
    digest of the other two, as the run reads them. Pinning a digest of the
    member itself would mean loading the network on every chain read; the
    sidecar digest plus the network pin cover the same inputs. Being a
    ledger row, it is pinned by the effective-ledger pin with no new
    mechanism: an edit to a scenario or the bundle settings marks the
    inputs and planning records out of date (``record.evaluate``). A
    sidecar that cannot be read is a named problem."""
    import pathlib

    from harness.guards import fingerprint
    from services.adequacy import stress

    d = pathlib.Path(project_dir)
    scenarios, error = stress.load_scenarios_checked(d)
    if error:
        return None, f"the stress scenarios cannot be read: {error}"
    try:
        config = stress.load_bundle_config(d)
    except stress.StressValidationError as exc:
        return None, f"the stress bundle settings cannot be read: {exc}"
    pinned = {"scenarios": scenarios, "bundle": config}
    if any(stress._multipliers(sc)[1] != 1.0 for sc in scenarios):
        # E4-48: weak sun or wind now also lowers units with failure data. A
        # member run before that may be wrong, so it reads out of date.
        pinned["weak_weather"] = "units with failure data too"
    return {
        "key": STRESS_INPUTS,
        "item": "Scenario stress member inputs",
        "value": fingerprint(pinned),
        "source": "stress scenarios",
        "provenance": "user",
    }, None


def ledger_for(project_dir, ledger: list | None) -> tuple[list | None, str | None]:
    """The ledger a project's chain reads: ``ledger`` plus its overrides,
    and for a stress member the row pinning its inputs (``stress_inputs_row``).
    None with the problem when the overrides or that row cannot be read."""
    if ledger is None:
        return None, None
    overrides, problem = read_overrides(project_dir)
    if overrides is None:
        return None, problem
    if not overrides:
        return ledger, None
    out = effective_ledger(ledger, overrides)
    if STRESS_MEMBER in overrides:
        row, problem = stress_inputs_row(project_dir)
        if row is None:
            return None, problem
        out = [
            r
            for r in out
            if not (isinstance(r, Mapping) and r.get("key") == STRESS_INPUTS)
        ] + [row]
    if CANDIDATE_MIX in overrides:
        from services.study_chain import mix as M

        row, problem = M.classes_row(project_dir)
        if row is None:
            return None, problem
        out = [
            r
            for r in out
            if not (isinstance(r, Mapping) and r.get("key") == M.CLASSES_KEY)
        ] + [row]
    return out, None


def assumptions(overrides: Mapping[str, Any]) -> list[dict]:
    """The overrides as stage-record assumptions (provenance user)."""
    return [
        {
            "item": r["item"],
            "provenance": "user",
            "moves_result": True,
            "value": r["value"],
            "source": r["source"],
            **({"unit": r["unit"]} if "unit" in r else {}),
        }
        for r in override_rows(overrides)
    ]


# ── the base's index ──────────────────────────────────────────────────────


def index_problems(raw: Any, meta_key: str = META_KEY) -> list[str]:
    """Why a stored index is not the documented shape (empty when it is).
    ``meta_key`` names the family whose index it is (``MIX_META_KEY``)."""
    noun = _INDEX_NOUN[meta_key]
    if not isinstance(raw, Mapping):
        return [f"the {noun} index is not an object"]
    if raw.get("schema_version") != SCHEMA_VERSION:
        return [f"the {noun} index has schema version {raw.get('schema_version')}"]
    forks = raw.get("forks")
    if not isinstance(raw.get("bundle_id"), str) or not isinstance(forks, list):
        return [f"the {noun} index has no bundle id or fork list"]
    for f in forks:
        if not (
            isinstance(f, Mapping)
            and isinstance(f.get("project_id"), str)
            and isinstance(f.get("name"), str)
            and isinstance(f.get("overrides"), Mapping)
        ):
            return [f"a {noun} fork entry is not readable"]
    run = raw.get("run")
    if run is not None and not (
        isinstance(run, Mapping) and isinstance(run.get("run_id"), str)
    ):
        return [f"the {noun} run record is not readable"]
    return []


def read_index(base_dir, meta_key: str = META_KEY) -> tuple[dict | None, str | None]:
    """(index, problem): None and no problem when the base has no bundle; an
    index that is there but unreadable is a named problem, never absent."""
    from services import project_meta

    raw, problem = project_meta.read_key_checked(base_dir, meta_key)
    if problem:
        return None, problem
    if raw is None:
        return None, None
    found = index_problems(raw, meta_key)
    return (None, found[0]) if found else (dict(raw), None)


def member_ids(base_dir) -> list[str] | None:
    """The stress bundle's member ids from the base's stress sidecar; None
    when the sidecar or its bundle block cannot be read."""
    import pathlib

    from services.adequacy.stress import StressValidationError, load_bundle_config

    try:
        cfg = load_bundle_config(pathlib.Path(base_dir))
    except (StressValidationError, OSError, ValueError):
        return None
    return [m["id"] for m in cfg["members"]]


def default_fork_overrides(members: list[str] | None) -> list[dict]:
    """One fork per stress member (best, average and worst by default)."""
    if members is None or len(members) != FORK_COUNT:
        raise BundleError(
            "scenario_bundle_no_members",
            "the stress bundle's three members cannot be read; name the three forks instead",
        )
    return [{STRESS_MEMBER: m} for m in members]


def check_forks(raw: Any, members: list[str] | None) -> list[dict]:
    """Exactly three distinct, valid override blocks."""
    if not isinstance(raw, list) or len(raw) != FORK_COUNT:
        raise BundleError(
            "scenario_bundle_fork_count",
            f"a scenario bundle has exactly {FORK_COUNT} forks",
        )
    problems, out = [], []
    for i, block in enumerate(raw, 1):
        found = override_problems(block, members)
        problems += [f"fork {i}: {p}" for p in found]
        if not found:
            out.append({k: block[k] for k in OVERRIDE_KEYS if k in block})
    if problems:
        raise BundleError("scenario_overrides_invalid", "; ".join(problems))
    if len({tuple(sorted(o.items())) for o in out}) != len(out):
        raise BundleError(
            "scenario_bundle_forks_not_distinct",
            "the three forks must differ in their overrides",
        )
    return out


# ── applying the overrides to a network copy ──────────────────────────────


def _scale(frame: pd.DataFrame | None, cols: list[str], f: float) -> None:
    if frame is not None and not frame.empty:
        have = [c for c in cols if c in frame.columns]
        if have:
            frame[have] = frame[have] * f


def apply_load_growth(n, f: float) -> None:
    """Every load's ``p_set``, static and time-varying, times ``f``."""
    if f == 1.0 or n.loads.empty:
        return
    names = list(n.loads.index)
    n.loads.loc[names, "p_set"] = n.loads.loc[names, "p_set"] * f
    _scale(n.loads_t.p_set, names, f)


def fuel_carriers(n) -> set[str]:
    """Carriers that burn fuel: ``co2_emissions`` above 0."""
    c = n.carriers
    if c.empty or "co2_emissions" not in c.columns:
        return set()
    return {
        str(k) for k, v in c["co2_emissions"].items() if pd.notna(v) and float(v) > 0
    }


def apply_fuel_price(n, f: float) -> list[str]:
    """Scale the fuel cost by ``f`` (module docstring); the run notes."""
    from services import fuel_curve

    if f == 1.0:
        return []
    fuels = fuel_carriers(n)
    notes: list[str] = []
    gens = n.generators
    fed_buses: set[str] = set()
    unpathed: list[str] = []
    curve, whole = [], []
    bus_carrier = (
        n.buses["carrier"].astype(str) if not n.buses.empty else pd.Series(dtype=str)
    )
    for g in gens.index:
        if str(gens.at[g, "carrier"]) not in fuels:
            continue
        has_curve = fuel_curve.curve_of(gens.loc[g].to_dict()) is not None
        on_fuel_bus = bus_carrier.get(str(gens.at[g, "bus"])) in fuels
        eff = gens.at[g, "efficiency"] if "efficiency" in gens.columns else 1.0
        # An hourly efficiency is the one the solve reads, whatever the single value says.
        eff_t = n.generators_t.get("efficiency")
        if eff_t is not None and g in eff_t.columns:
            hourly = eff_t[g].fillna(eff)
            eff = hourly[hourly > 0].min()  # an hour at 0 burns nothing
        burns = has_curve or (pd.notna(eff) and float(eff) < 1.0)
        if not (on_fuel_bus or burns):
            # An emitting supply onto a non-fuel bus at efficiency 1 is an
            # energy import (a grid supply) or a genset modelled without its
            # fuel: its price stays, and the run notes name it (C4).
            unpathed.append(str(g))
            continue
        fed_buses.add(str(gens.at[g, "bus"]))
        if has_curve:
            curve.append(g)
        else:
            whole.append(g)
    if curve:
        gens.loc[curve, "fuel_price"] = gens.loc[curve, "fuel_price"] * f
    if whole:
        gens.loc[whole, "marginal_cost"] = gens.loc[whole, "marginal_cost"] * f
        _scale(n.generators_t.marginal_cost, whole, f)
        notes.append(
            "fuel price: marginal cost scaled whole (fuel and O&M are one number) for "
            + ", ".join(map(str, whole))
        )
    links = n.links
    scaled_links, kept_links = [], []
    for k in links.index:
        b0 = str(links.at[k, "bus0"])
        if bus_carrier.get(b0) not in fuels:
            continue
        (kept_links if b0 in fed_buses else scaled_links).append(k)
    if scaled_links:
        links.loc[scaled_links, "marginal_cost"] = (
            links.loc[scaled_links, "marginal_cost"] * f
        )
        _scale(n.links_t.marginal_cost, scaled_links, f)
    if kept_links:
        notes.append(
            "fuel price: not scaled on links whose fuel is priced at its supply generator: "
            + ", ".join(map(str, kept_links))
        )
    stores = [
        f"{comp} {name}"
        for comp, df in (("StorageUnit", n.storage_units), ("Store", n.stores))
        for name in df.index
        if str(df.at[name, "carrier"]) in fuels
        and float(df.at[name, "marginal_cost"] or 0) != 0
    ]
    if stores:
        notes.append(
            "fuel price: not scaled (no fuel price to scale): " + ", ".join(stores)
        )
    if unpathed:
        notes.append(
            "fuel price: not scaled (no fuel path identified): " + ", ".join(unpathed)
        )
    return notes


def stress_windows(member: Mapping, snapshots: pd.Index) -> list[tuple[str, pd.Index]]:
    """``(stress_id, hours)`` for each stressed entry of a member's time base.

    In ``stress_bundle`` a stressed entry is one representative day standing
    for ``weight_days`` days of its month. On the hourly network that is
    ``weight_days`` days of hours from the entry's start; a window that would
    run past its month end is moved back to end there, so it keeps its full
    weight (capped at the month's own length)."""
    out = []
    for part in member.get("time_base") or []:
        sid = part.get("stress_id")
        if not sid:
            continue
        start = pd.Timestamp(part["start"])
        span = pd.Timedelta(days=float(part["weight_days"]))
        month_start = start.normalize().replace(day=1)
        month_end = month_start + pd.offsets.MonthBegin(1)
        end = min(start + span, month_end)
        start = max(month_start, end - span)
        hours = snapshots[(snapshots >= start) & (snapshots < end)]
        out.append((str(sid), hours))
    return out


def _series(n, comp: str, attr: str, name: str) -> pd.Series:
    t = getattr(getattr(n, f"{comp}_t"), attr)
    if t is not None and name in t.columns:
        return t[name]
    return pd.Series(float(getattr(n, comp).at[name, attr]), index=n.snapshots)


def _period_windows(
    member: Mapping, snapshots: pd.Index, period
) -> list[tuple[str, pd.Index]]:
    """``stress_windows`` on one investment period's hours: the windows are
    found on that period's timestamps and returned as entries of the full
    (period, timestep) index, so no other period's hours are touched."""
    if period is None:
        if isinstance(snapshots, pd.MultiIndex):
            raise BundleError(
                "scenario_stress_multi_period",
                "a stress member of a multi-period network names its period",
            )
        return stress_windows(member, snapshots)
    if not isinstance(snapshots, pd.MultiIndex):
        raise BundleError(
            "scenario_stress_multi_period",
            f"the network has no investment period {period}",
        )
    own = snapshots[snapshots.get_level_values(0) == period]
    ts = pd.DatetimeIndex(own.get_level_values(-1))
    return [(sid, own[ts.isin(hours)]) for sid, hours in stress_windows(member, ts)]


def apply_stress_member(
    n, member: Mapping, scenarios: list[dict], period=None
) -> list[str]:
    """Apply each stressed entry of ``member`` to its hours (module docstring).
    On a multi-period network ``member`` is the member of investment period
    ``period`` and touches that period's hours only (DC coherence C#01)."""
    from services.adequacy.stress import _parametric_mutate

    by_id = {str(sc.get("id")): sc for sc in scenarios or []}
    notes = []
    windows = _period_windows(member, n.snapshots, period)
    # Each event mutates the unstressed network, so entries whose windows
    # overlap never compound: an overlapped hour takes the later event.
    base = n.copy()
    for sid, hours in windows:
        sc = by_id.get(sid)
        if sc is None:
            raise BundleError(
                "scenario_stress_missing",
                f"the stress scenario '{sid}' of the member is gone",
            )
        if hours.empty:
            continue
        m = base.copy()
        _parametric_mutate(sc)(m)
        for comp, attr in (("loads", "p_set"), ("generators", "p_max_pu")):
            for name in getattr(n, comp).index:
                before, after = (
                    _series(base, comp, attr, name),
                    _series(m, comp, attr, name),
                )
                if before.equals(after):
                    continue
                new = _series(n, comp, attr, name).copy()
                new.loc[hours] = after.loc[hours]
                getattr(getattr(n, f"{comp}_t"), attr)[name] = new
        where = f"period {period}, " if period is not None else ""
        first = hours[0][-1] if period is not None else hours[0]
        notes.append(
            f"stress '{sid}' applied to {len(hours)} snapshots from {where}{first}"
        )
    return notes


def apply_overrides(
    n, overrides: Mapping[str, Any], *, member: Mapping | None, scenarios: list[dict]
) -> list[str]:
    """Apply a fork's overrides to ``n`` (a private copy); the run notes.
    On a multi-period network ``member`` is ``{BY_PERIOD: {period: member}}``
    (``bundle_chain._member``): each period's member on its own hours."""
    notes: list[str] = []
    if STRESS_MEMBER in overrides:
        if member is None:
            raise BundleError(
                "scenario_stress_missing",
                f"the stress member '{overrides[STRESS_MEMBER]}' is not in the bundle",
            )
        by_period = member.get(BY_PERIOD) if isinstance(member, Mapping) else None
        if by_period is None:
            notes += apply_stress_member(n, member, scenarios)
        else:
            for period, m in by_period.items():
                notes += apply_stress_member(n, m, scenarios, period)
    if LOAD_GROWTH in overrides:
        apply_load_growth(n, float(overrides[LOAD_GROWTH]))
    if FUEL_PRICE in overrides:
        notes += apply_fuel_price(n, float(overrides[FUEL_PRICE]))
    if CANDIDATE_MIX in overrides:
        from services.study_chain import mix as M

        notes += M.apply_mix(n, overrides[CANDIDATE_MIX])
    return notes
