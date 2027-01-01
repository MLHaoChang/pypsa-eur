"""Island survival of the plan as built (study harness 12; GK A Q1 (a)).

``survival(n, island)`` solves a private copy of the solved network with
every extendable asset fixed at its solved size and the island rows of the
project's own solve (``services.solver.island.add_island_rows``) added as a
check, per investment period. Nothing is sized, so the answer is about the
plan the project has: it holds the sidecar's N+k ride-through over
``sustained_h`` and its islanding step, or it does not.

Four outcomes, never folded into one another:

* ``survives``: the LP with the rows is optimal (the solver's condition is
  ``optimal``; a time or iteration limit, or a suboptimal or imprecise
  ending, is not) and no event row is short;
* ``fails``: a row the fixed sizes cannot hold (a fixed check that is short,
  an infeasible LP, or an event row short of its step), each named;
* ``not_evaluated``: the rows could not be built from the sidecar and the
  network (any other ``IslandRefusal``), or the solver ended any other way
  (an error, a time limit);
* ``not_solved``: the network has no solved sizes to fix.

The caller's network is never written: the copy is the only thing solved.
The solve is plain HiGHS, as the island study's variants are, not the
project's own solver settings.
"""

from __future__ import annotations

import math

import pandas as pd

from services.adequacy.sweep import _CAPACITY_ATTRS

SURVIVES, FAILS, NOT_EVALUATED, NOT_SOLVED = (
    "survives",
    "fails",
    "not_evaluated",
    "not_solved",
)

#: The solved dispatch table an asset of each class is in after a solve.
_DISPATCH = {
    "generators": "p",
    "storage_units": "p",
    "stores": "e",
    "links": "p0",
    "lines": "p0",
    "transformers": "p0",
}


class NotSolved(ValueError):
    """An extendable asset has no solved size, so there is no plan to fix."""


def fix_design(n) -> list[str]:
    """Fix every extendable asset of ``n`` at its solved size, in place:
    ``*_nom = *_nom_opt`` and ``*_nom_extendable = False`` for generators,
    storage units, stores, links, lines and transformers. Returns the
    ``"<table>/<name>"`` of each asset fixed. ``NotSolved`` when a solved
    size is missing or not a number, or the asset is not in the solved
    dispatch (added since the solve: PyPSA holds ``*_nom_opt`` 0 for it), so
    it is never fixed at 0 instead.

    Not ``sweep.freeze_capacities`` (it keeps extendability on and lets the
    LP build a micro-MW) nor ``process_uc._fix_capacities`` (it fixes a
    missing size at 0): the check needs every size off the LP and no guess."""
    fixed = []
    from services.solver import built_rings

    built_rings.fix(n, built_rings.solved_sizes(n))
    for table, nom in _CAPACITY_ATTRS:
        df = getattr(n, table)
        ext = f"{nom}_extendable"
        if df.empty or ext not in df.columns:
            continue
        for name in df.index[df[ext].astype(bool)]:
            opt = df.at[name, f"{nom}_opt"] if f"{nom}_opt" in df.columns else None
            if (
                opt is None
                or pd.isna(opt)
                or not math.isfinite(float(opt))
                or name not in getattr(n, f"{table}_t")[_DISPATCH[table]].columns
            ):
                raise NotSolved(f"{name} is extendable and has no solved size")
            df.at[name, nom] = float(opt)
            df.at[name, ext] = False
            fixed.append(f"{table}/{name}")
    return fixed


def extendable(n) -> list[str]:
    """``"<table>/<name>"`` of every asset still extendable."""
    out = []
    for table, nom in _CAPACITY_ATTRS:
        df = getattr(n, table)
        ext = f"{nom}_extendable"
        if not df.empty and ext in df.columns:
            out += [f"{table}/{name}" for name in df.index[df[ext].astype(bool)]]
    return out


def _solved(n) -> bool:
    objective = getattr(n, "objective", None)
    try:
        return objective is not None and math.isfinite(float(objective))
    except (TypeError, ValueError):
        return False


def _solve(n, extra_functionality, **kw):
    from services.solver.committable_ramp import wrap_lp
    from services.solver.link_ports import ensure_link_port_frames

    ensure_link_port_frames(n)  # the private copy; study harness #42
    if isinstance(n.snapshots, pd.MultiIndex):
        kw["multi_investment_periods"] = True
    return n.optimize(
        solver_name="highs", extra_functionality=wrap_lp(n, extra_functionality), **kw
    )


def _facts(facts) -> dict:
    facts = facts or {}
    return {
        "periods": {
            str(p): {
                "window_snapshots": v.get("window_snapshots"),
                "critical_peak_mw": v.get("critical_peak_mw"),
            }
            for p, v in (facts.get("periods") or {}).items()
        },
        "critical_loads": list(facts.get("critical_loads") or []),
        "seamless_bridge": facts.get("seamless_bridge"),
        "fuel": dict(facts.get("fuel") or {}),
        "missing": dict(facts.get("missing") or {}),
    }


def survival(n, island, *, solve=None) -> dict:
    """The outcome for the solved network ``n`` and its validated island
    sidecar ``island`` (``island_config.load_island_config`` / ``validate``,
    never the raw file): ``{state, reason, shortfalls, binding, fixed, solves, solver, sustained_h,
    scenarios, periods, critical_loads, seamless_bridge, fuel, missing}``.
    ``shortfalls`` are ``{row, sentence}``; ``reason`` is words, None when
    the island survives. ``solves`` is 1 once the check's solve was attempted
    (0 when there was no plan to fix) and ``solver`` its ``{status,
    condition}``, for the caller that charges a solve budget; the function
    opens no solver context and writes neither ``n`` nor ``n.meta``. ``solve(n, extra_functionality, **kw)`` returns
    ``(status, condition)``; HiGHS by default."""
    from services.adequacy.energization import apply_energization, wrap_lp
    from services.solver import island as rows
    from services.solver import run_deadline
    from services.solver.candidate_start import not_running

    req = island["requirements"]
    out = {
        "state": NOT_SOLVED,
        "reason": None,
        "shortfalls": [],
        "binding": [],
        "fixed": [],
        "solves": 0,
        "solver": None,
        "sustained_h": float(req["values"]["sustained_h"]),
        "scenarios": list(req["scenarios"]),
        **_facts(None),
    }
    if not _solved(n):
        return {**out, "reason": "the network has no solved plan"}
    from services.study.findings import copy_network

    try:
        c = copy_network(n)
        if isinstance(n.snapshots, pd.MultiIndex):
            c.snapshots.name = "snapshot"  # PyPSA's copy() drops the MultiIndex name
        c._island_facts = (
            None  # the plan's own solve left its own: only this check's count
        )
        # E1-38: what the plan built started from standstill, also with its size fixed here.
        not_running(c)
        out["fixed"] = fix_design(c)
        # A fixed-size run: the linearised unit commitment still commits (#448 §3.1),
        # but only the gensets the own solve committed (it never commits one it sizes).
        setattr(c, rows.FIXED_DESIGN_ATTR, True)
        setattr(c, rows.AS_SIZED_ATTR, frozenset(rows.uc_gensets(n, island)[1]))
        apply_energization(c)
    except NotSolved as exc:
        return {**out, "reason": str(exc)}
    except Exception as exc:  # noqa: BLE001 — a check that could not be set up is no verdict
        return {
            **out,
            "state": NOT_EVALUATED,
            "reason": f"the island check could not be set up ({type(exc).__name__})",
        }
    out["solves"] = 1  # from here the solve is attempted, whatever its ending
    # Task 83: the planned stops of process units, as the plan has them. ``c`` is a copy: nothing to undo.
    from services.adequacy import planned_stops

    planned_stops.apply(c)
    try:
        with rows.linearised_uc(c, island) as kw:
            status, condition = (solve or _solve)(
                c,
                planned_stops.wrap_lp(
                    c, wrap_lp(c, rows.island_extra_functionality(island, check=True))
                ),
                **kw,
            )
    except rows.IslandRefusal as exc:
        if condition := getattr(exc, "condition", None):
            solver = {"status": "warning", "condition": condition}
            reason = (
                f"the island check reached its time limit of {run_deadline.length():g} s ({exc.done}), "
                "so there is no verdict"
            )
            return {**out, "state": NOT_EVALUATED, "reason": reason, "solver": solver}
        short = getattr(exc, "short", None)
        if (
            short is None
        ):  # the rows could not be built: a bad input is not a failed plan
            return {
                **out,
                "state": NOT_EVALUATED,
                "reason": f"the island rows could not be built: {exc}",
            }
        return {
            **out,
            "state": FAILS,
            "reason": exc.row
            if getattr(exc, "says_all", False)
            else f"{exc.row}: the plan as built is short by {short:.4g}{exc.missing}",
        }
    except Exception as exc:  # noqa: BLE001 — a solver that broke is no verdict, in words
        return {
            **out,
            "state": NOT_EVALUATED,
            "reason": f"the island check's solve stopped with an error ({type(exc).__name__})",
        }
    facts = getattr(c, "_island_facts", None)
    out.update(
        _facts(facts), solver={"status": str(status), "condition": str(condition)}
    )
    # a row the storage holds only while it charges is short where the solve failed, never on its own
    infeasible = str(condition) in rows.INFEASIBLE
    short = [
        {"row": sh["row"], "sentence": rows.shortfall_sentence(sh)}
        for sh in rows.island_shortfalls(facts, idle=infeasible)
    ]
    # a tank that is too small has no row in the solve: the arithmetic fails the plan, however the solve ended
    if fuel := rows.fuel_shortfall(facts):
        short.append({"row": "Island-fuel", "sentence": f"{rows.capital(fuel)}."})
    if status == "ok" and str(condition) == "optimal" and not short:
        why = rows.not_checked_reason(
            {"status": str(status), "condition": str(condition), "facts": facts}
        )
        if why:
            return {**out, "state": NOT_EVALUATED, "reason": why}
        if (facts.get("fuel") or {}).get("status") == "pipeline":
            return {**out, "state": NOT_EVALUATED, "reason": rows.PIPELINE_WORDS}
        return {**out, "state": SURVIVES, "binding": rows.binding_rows(c)}
    if short or infeasible:
        return {
            **out,
            "state": FAILS,
            "shortfalls": short,
            "reason": (
                "; ".join(f"{s['row']}: {s['sentence']}" for s in short)
                if short
                else ". ".join(
                    filter(
                        None,
                        (
                            "the plan as built cannot hold the island rows (the solve with them is infeasible)",
                            rows.fuel_level_words(facts),
                        ),
                    )
                )
            ),
        }
    return {
        **out,
        "state": NOT_EVALUATED,
        "reason": (
            f"the island check's solve ended with status {status}"
            if str(condition) == "optimal"
            else f"the island check's solve ended {str(condition).replace('_', ' ')}, not optimal"
        ),
    }


# ── the input rules (GK A I8, I9) ──────────────────────────────────────────


def island_buses(n, island) -> set[str]:
    """The island's own buses: the bus of every unit the island sidecar names
    that the network has (the set the island rows cover). A genset or
    storage modelled as a Link counts on its output bus."""
    return set(_unit_buses(n, island).values())


def _unit_buses(n, island) -> dict[str, str]:
    """``{unit: bus}`` for every sidecar unit the network has (see ``island_buses``)."""
    out = {}
    for unit in island["units"]:
        for table, col in (
            ("generators", "bus"),
            ("storage_units", "bus"),
            ("loads", "bus"),
            ("stores", "bus"),
            ("links", "bus1"),
        ):
            df = getattr(n, table)
            if unit in df.index:
                out[unit] = str(df.at[unit, col])
    return out


#: The tables whose rows supply a bus directly, each with its nominal capacity column. A row the
#: sidecar does not name on a bus that holds a sidecar unit marks that bus as the mainland's (#46),
#: when it can deliver (#49).
_SUPPLY_TABLES = {"generators": "p_nom", "storage_units": "p_nom", "stores": "e_nom"}


def _can_deliver(df, name, nom) -> bool:
    """False when row ``name`` has no capacity and cannot grow any: its ``{nom}_max`` when
    extendable, else ``nom``, is exactly 0 (#49). Fails closed (GK A C4): NaN, a missing column
    or a non-numeric value reads as able to deliver."""
    try:
        size = f"{nom}_max" if bool(df.at[name, f"{nom}_extendable"]) else nom
        return float(df.at[name, size]) != 0.0
    except (KeyError, TypeError, ValueError):
        return True


def _is_port(value) -> bool:
    """False for an unset port: None, NaN, ``pd.NA``, a blank string or the text "nan"
    (GK A 29)."""
    if pd.api.types.is_scalar(value) and pd.isna(value):
        return False
    return str(value).strip() not in ("", "nan")


def _ports(df, name) -> tuple[str, ...]:
    """Every bus a branch row connects (``bus0``, ``bus1``, ``bus2``, ...), unset ports left
    out."""
    return tuple(
        str(df.at[name, col])
        for col in df.columns
        if col.startswith("bus") and col[3:].isdigit() and _is_port(df.at[name, col])
    )


#: The supply tables with an hourly availability, each with its PyPSA component name (SH 56).
_AVAILABILITY = {"generators": "Generator", "storage_units": "StorageUnit"}


def _never_available(n, table, name) -> bool:
    """SH 56 (owner decision, option 3): True when the row's ``p_max_pu`` is exactly 0 in every hour
    of this network's data (its static value where it has no series). Fails closed: a NaN, a
    missing column or anything unreadable reads as available."""
    comp = _AVAILABILITY.get(table)
    if comp is None:
        return False
    try:
        hourly = n.get_switchable_as_dense(comp, "p_max_pu")[name]
        values = pd.to_numeric(hourly, errors="coerce")
        return len(values) > 0 and bool(
            (values == 0.0).all()
        )  # a NaN hour is not 0: available
    except Exception:  # noqa: BLE001 - unreadable availability is no evidence of none (GK A C4)
        return False


def _idle_supplies(n, island) -> list[str]:
    """SH 56: the unlisted supplies on a unit's bus that ``_units_on_mainland`` leaves out because
    they are never available, sorted; they are named on the tie row, never dropped silently."""
    from services.adequacy.slack import is_slack_name, slack_generator_mask

    unit_buses = set(_unit_buses(n, island).values())
    named = set(island["units"])
    out = []
    for table, nom in _SUPPLY_TABLES.items():
        df = getattr(n, table)
        slack = slack_generator_mask(df) if table == "generators" else None
        for name in df.index:
            if (
                (slack is not None and bool(slack.at[name]))
                or is_slack_name(name)
                or name in named
            ):
                continue
            if (
                str(df.at[name, "bus"]) in unit_buses
                and _can_deliver(df, name, nom)
                and _never_available(n, table, name)
            ):
                out.append(str(name))
    return sorted(out)


def _listed(names: list[str], limit: int = 5) -> str:
    """At most ``limit`` names, then "and N more" (GK A C3)."""
    shown = ", ".join(names[:limit])
    return shown + (f" and {len(names) - limit} more" if len(names) > limit else "")


def _mainland_links(n, own: set[str]) -> dict[str, dict[str, str]]:
    """``{link: {grid-side bus: marker}}`` for each Link with every port on the units' buses
    ``own`` that feeds the mainland's supply in and can deliver: tagged
    ``eh_role == "grid_import"`` (its ``bus0`` the grid side), or with an end on a bus tagged
    ``eh_poc`` (that end the grid side, as ``archetypes.select_import_links`` reads it).

    #48: an untagged Link with no end on an ``eh_poc`` bus is not a mainland feed. Topology alone
    cannot tell it from the island's own feeder (``hospital_feeder``, ``site_transformer``), and a
    Link from an unlisted supply is caught anyway: on a unit's bus by that supply, off the
    island as a tie. Every port is read (SH 55): a Link counts when all its ports are on ``own``,
    and an ``eh_poc`` match on any port names that port; a Link with a port off the island is the
    tie check's. A ``grid_import`` Link names ``bus0`` by its role and, as well, any port beyond
    ``bus1`` (``bus2``, ...) on an ``eh_poc`` bus (GK A C5); its ``bus0`` and ``bus1`` read exactly as
    #1567 read them, so an ``eh_poc`` ``bus1`` is not named. A feed is read by its size alone: a normally-open feed with capacity is
    still the mainland's, and whether it carries power is the tie's open or closed answer."""
    from services.adequacy.archetypes import _poc_buses

    poc = _poc_buses(n)
    role = n.links["eh_role"].astype(str) if "eh_role" in n.links.columns else None
    out = {}
    for name in n.links.index:
        ends = _ports(n.links, name)
        if not set(ends) <= own or not _can_deliver(n.links, name, "p_nom"):
            continue
        if role is not None and role.at[name] == "grid_import":
            extra = set(ends) - {str(n.links.at[name, b]) for b in ("bus0", "bus1")}
            grid = {bus: "eh_poc" for bus in sorted(extra & poc)}
            grid[str(n.links.at[name, "bus0"])] = "grid_import"
        else:
            grid = {bus: "eh_poc" for bus in sorted(set(ends) & poc)}
        if grid:
            out[str(name)] = grid
    return out


def _units_on_mainland(n, island) -> dict | None:
    """#46 (GK A N5): the refusal when a sidecar unit sits on a bus that reads as the mainland's,
    else None. The island is never repaired here: a unit on the mainland is a sidecar error, and
    the gate says so (#1079: what cannot be read is no evidence, never ``no_tie``).

    A bus reads as the mainland's when it also hosts a supply the sidecar does not list and that
    can deliver (#49). When the mainland's supply arrives only through a Link, the grid side of a
    Link ``_mainland_links`` reads as the mainland feed names it (#48)."""
    unit_bus = _unit_buses(n, island)
    named = set(island["units"])
    foreign: dict[str, list[str]] = {}
    from services.adequacy.slack import is_slack_name, slack_generator_mask

    for table, nom in _SUPPLY_TABLES.items():
        df = getattr(n, table)
        # An LP slack (load shedding, DSR, VoLL) is not a real asset: never a mainland supply (GK A S1).
        slack = slack_generator_mask(df) if table == "generators" else None
        for name in df.index:
            if (slack is not None and bool(slack.at[name])) or is_slack_name(name):
                continue
            bus = str(df.at[name, "bus"])
            if (
                name not in named
                and bus in unit_bus.values()
                and _can_deliver(df, name, nom)
                and not _never_available(n, table, name)
            ):
                foreign.setdefault(bus, []).append(str(name))
    feeds = _mainland_links(n, set(unit_bus.values()))
    links = list(feeds)
    for grid in feeds.values():
        for bus in grid:
            foreign.setdefault(bus, [])
    if not foreign:
        return None
    units = sorted(u for u, b in unit_bus.items() if b in foreign)
    buses = sorted({unit_bus[u] for u in units})
    why = []
    for bus in buses:
        on = ", ".join(u for u in units if unit_bus[u] == bus)
        reasons = []
        if foreign[bus]:
            reasons.append(
                f"it hosts {', '.join(sorted(foreign[bus]))}, which the island sidecar does not list"
            )
        tagged = [link for link in links if feeds[link].get(bus) == "grid_import"]
        poc_fed = [link for link in links if feeds[link].get(bus) == "eh_poc"]
        if tagged:
            reasons.append(
                f"it is the grid side (bus0) of the grid-import link {', '.join(tagged)}"
            )
        if poc_fed:
            reasons.append(
                f"it is the eh_poc (point-of-connection) end of the link {', '.join(poc_fed)}"
            )
        why.append(
            f"{on} sits on bus {bus}, which reads as the mainland's: {' and '.join(reasons)}"
        )
    words = (
        "; ".join(why)
        + ". Move the unit off that bus, or list that bus's supply in the "
        "island sidecar if the bus really is part of the island."
    )
    return {
        "state": "unit_on_mainland",
        "units": units,
        "buses": buses,
        "links": links,
        "reason": words,
    }


def _ties(n, own: set[str]) -> list[tuple[str, str]]:
    """(component, name) of every branch between the island and anything
    else: a Link (any of its ports), Line or Transformer with an end on one of
    the island's own buses ``own`` and an end off them. A branch with every
    end off the island (mainland-internal) is not a tie."""
    out = []
    for comp, table in (
        ("Link", "links"),
        ("Line", "lines"),
        ("Transformer", "transformers"),
    ):
        df = getattr(n, table)
        for name in df.index:
            ends = set(_ports(df, name))
            if ends & own and ends - own:
                out.append((comp, str(name)))
    return out


def _carries(n, comp, name) -> bool:
    """True when the branch can carry power in either direction in any hour."""
    table, nom = {
        "Link": ("links", "p_nom"),
        "Line": ("lines", "s_nom"),
        "Transformer": ("transformers", "s_nom"),
    }[comp]
    df = getattr(n, table)
    if not _can_deliver(df, name, nom):
        return False
    limits = ("p_max_pu", "p_min_pu") if comp == "Link" else ("s_max_pu",)
    for attr in limits:
        per_hour = n.get_switchable_as_dense(comp, attr)[name]
        if bool((per_hour.fillna(1.0).abs() > 0).any()):
            return True
    return False


def _unmarked_warning(n, island, own: set[str]) -> dict:
    """SH 54: ``{unmarked_links, warning}`` naming each Link with every port on the island's buses
    ``own`` that can deliver, that the sidecar does not list as a unit and that nothing marks as a
    mainland feed, which #48 reads as the island's own feeder; ``{}`` when there is none.
    ``_units_on_mainland`` has already refused every marked feed, so each Link left here is
    unmarked."""
    named = set(island["units"])
    links = sorted(
        str(name)
        for name in n.links.index
        if name not in named
        and set(_ports(n.links, name)) <= own
        and _can_deliver(n.links, name, "p_nom")
    )
    if not links:
        return {}
    one = len(links) == 1
    return {
        "unmarked_links": links,
        "warning": (
            f"{_listed(links)} "
            + (
                "joins island buses and carries no grid-import or point-of-connection tag, so "
                "it is read as the island's own feeder. If it brings"
                if one
                else "join island buses and carry no grid-import or point-of-connection tag, so "
                "each is read as the island's own feeder. If one brings"
            )
            + " the mainland supply in, set its eh_role to grid_import or tag its grid-side bus "
            "eh_poc."
        ),
    }


def _idle_warning(n, island) -> dict:
    """SH 56: ``{idle_supplies, idle_warning}`` for the never-available supplies left out, else ``{}``."""
    idle = _idle_supplies(n, island)
    if not idle:
        return {}
    return {
        "idle_supplies": idle,
        "idle_warning": (
            f"{_listed(idle)} "
            + (
                "sits on an island bus without being listed in the island sidecar, but it is"
                if len(idle) == 1
                else "sit on island buses without being listed in the island sidecar, but they are"
            )
            + " never available (p_max_pu is 0 in every hour), so "
            + ("it is" if len(idle) == 1 else "they are")
            + " not read as a mainland supply."
        ),
    }


def tie_state(n, island) -> dict:
    """``{state, ties, carrying}``: ``open`` when every branch between the
    island's own buses (``island_buses``) and any other bus is at 0 in both
    directions in every hour (the island runs alone), ``closed`` naming each
    branch that can carry power, ``no_tie`` when no branch leaves the island
    and ``no_island`` when the network has none of the sidecar's units. ``no_tie`` also carries
    ``unmarked_links`` and ``warning`` when an internal Link is read as the island's own feeder
    (``_unmarked_warning``). Any of the three carries ``idle_supplies`` and ``idle_warning`` when an
    unlisted supply is left out for being never available (``_idle_warning``, SH 56).
    ``unit_on_mainland`` (with ``units``, ``buses``, ``links`` and ``reason``)
    refuses when a sidecar unit sits on a bus that reads as the mainland's
    (``_units_on_mainland``).

    A bus with no sidecar unit on it is off the island, so a feeder to such a
    bus reads as a tie (closed when it carries power): never an open tie
    that is not one."""
    own = island_buses(n, island)
    if not own:
        return {"state": "no_island", "ties": [], "carrying": []}
    refused = _units_on_mainland(n, island)
    if refused is not None:
        return refused
    ties = _ties(n, own)
    idle = _idle_warning(n, island)
    if not ties:
        return {
            "state": "no_tie",
            "ties": [],
            "carrying": [],
            **_unmarked_warning(n, island, own),
            **idle,
        }
    carrying = [name for comp, name in ties if _carries(n, comp, name)]
    return {
        "state": "closed" if carrying else "open",
        "ties": [name for _c, name in ties],
        "carrying": carrying,
        **idle,
    }


def critical_state(n, island) -> dict:
    """``{state, loads, network_only, sidecar_only}``: ``tagged`` when the
    loads the network marks critical (``critical_load``) are exactly the
    loads the island sidecar marks critical, and there is one; ``none`` when
    neither names a load; else ``mismatch`` with each side's own."""
    from services.adequacy import critical_load
    from services.adequacy.dc_backup import critical_loads

    net = critical_load.critical_loads(n)
    side = set(critical_loads(island))
    state = "none" if not net and not side else "tagged" if net == side else "mismatch"
    return {
        "state": state,
        "loads": sorted(net & side),
        "network_only": sorted(net - side),
        "sidecar_only": sorted(side - net),
    }
