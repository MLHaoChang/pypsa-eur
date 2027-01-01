# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""Which correction of the Monte Carlo a stored study was made with.

A study saved before a correction may hold wrong figures although nobody
edited the network. The energy-hub study is the one study record a project
keeps on disk, so it carries ``ENGINE_KEY``; the other studies live only as
long as the process, whose engine is this one.

Revision 2 (E4-02, E4-03): capacity summed in float64, and batteries and
repairs on the time index's steps. A record from before it is spared only when
the network it was made on proves both make no difference: every step one hour,
no Link, and every sampled capacity a fixed whole number of MW. Any doubt marks
it.

Revision 3: outages the runs hardly hold count in the range (``rare_outages``).
It can only take a "pass" away, so an older study that says "pass" is marked,
whatever its network, and any other verdict stands.

Revision 4 (E4-06): the feeders of a must-stay-on bus carry no more than their
MW. The hours themselves change, so an older study with such feeders is marked
whatever it says.

Revision 5: a "pass" that rests on supply without failure data is not decided.
Like revision 3 it can only take a "pass" away. Also (E4-51): a grid whose units
have no outage data gives no more than they have left after its own loads. The
hours themselves change, so an older study is marked, whatever it says, unless
its report or its network shows that no such grid stood behind its Links.

Also (E1-46): a load counts by its bus, and a bus named DC, LV or low voltage is
electric. An older study is marked when its network has a bus or a load that
reads differently now.

Beside the revisions: a study made with an assumed range (``assumed_ranges``)
is marked when an update changed one of the ends it used, and only then.

Revision 6 (E4-11): a staged plan reaches its goal in every stage, not on the
average year. An older "pass" is marked when its study has more than one stage,
or does not say how many.

Revision 7 (BATTERY-RELIEF-2): while a grid connection is in service a battery
relieves it only through a stated automatic control. A record from before it is
spared where the network has no battery that serves hours, or shows no grid
connection with a size, unless several of its Links are one physical connection:
those fail together from this revision on.

Revision 8 (E4-56): a generator or Link counts as the units it stands for, not
as one machine. The hours themselves change, so an older study is marked,
whatever it says, when in its network and settings a plant that can fail has a
unit size below its own. Its outage table also takes no plant at its average
output any more: a study with more than eight plants with an hourly
availability is marked too.

Revision 9 (E4-28, E4-29, E4-37): what such a bus and its Links give the hub is
limited too, and Links inside the hub that carry too little take a "pass" away.
The same studies are marked as for revisions 3 and 4.

Revision 10 (E4-35): where a week stands for the year, storage enters it as the
outages before left it (``run_up``), not full. An older study is spared only
when its network has no storage, or none of its hours stand for others.

Revision 11 (E4-39): outages that rarely come together count in the range. It can
only take a "pass" away, as revision 3.

Revision 12 (E4-32): the study draws until the whole range lies on one side of
the goal. Older verdicts were taken after a fixed number of draws and with a
narrower range, so every one of them is marked. Without a goal nothing was
judged, and the study stays valid.

Revision 13 (E4-38): a supply counts only while an open branch path joins it to
a load, loads that nothing open joins hold a pass back, and stores that reach
only some loads give no more than those need. An older study is marked when that
is so for some supply or load of its network
(``link_supply.reach_matters``), or when that network is not at hand.

Revision 14 (E4-52): a load that no branch joins to the hub or to the grid, or
one on a part of the site with an import of its own, used to drop out of the
certification. An older study is marked when its network has one
(``archetypes.unconnected_refusal``) or is not at hand.

Revision 15 (E1-47, E1-49): a unit is in service in the periods the solve has it
in. One without a build year and with a lifetime was in none, and one without a
lifetime never ended. An older study of a staged plan is marked, whatever it
says, unless its network shows that no unit is in other periods now.

Revision 16 (E4-60): of several batteries the one more likely to be no help in a
failure covers the planned use first. An older study of a site with more than
one battery, at least one of them with an automatic control, is marked: it has
no hours, or hours from another order.

Revision 17 (E4-50): a load named like a bus no longer decides whether that bus
is electric. An older study with any figures is marked when its network has such
a clash. The record holds neither names nor carriers, so without the network
(a comparison of saved projects) this reason marks nothing: the clash is rare,
and a mark on every study would hide the real cases.

Revision 18: the weak-grid study shares its connection cap between import Links
by their size, not evenly. An older weak-grid study with any figures is marked
when its network has import Links of different size, or is not at hand.

Revision 19 (E4-40): a generator that burns a fuel has to start when it is
called, and may fail to, alone or with others. An older study is spared only
when its network has none that can.

Revision 20 (E4-13): a line, transformer or Link inside the site that a load
can't do without counts with its whole time out on the upper end. It can only
take a "pass" away; one from before is spared where no such branch has outage
data.
"""

from __future__ import annotations

import numpy as np

from services.adequacy.assumed_ranges import ends_changed
from services.adequacy.metrics import name_clash

ENGINE_REVISION = 20
ENGINE_KEY = "reliability_engine"

#: ``report_freshness``'s reason for a study this module marks.
REASON = "reliability_engine"

#: The cause in words, before what to do about it. The screens' sentences
#: (``frontend/src/utils/correctedStudy.ts``) repeat it; a test holds them
#: together.
CORRECTED_TEXT = (
    "An app update corrected the reliability calculation after the study ran."
)
#: The same for a study that only a changed end of an assumed range marks.
RANGE_TEXT = "An app update changed the assumed failure data that this study used."

#: Added to it where the average of several periods may have passed.
STAGES_TEXT = "The goal now has to be met in every period."

#: Added to it where the battery rule is a cause.
BATTERY_TEXT = (
    "A battery now counts at the grid connection only with a stated automatic control."
)

_MC_STAGES = ("mc_certify", "front")


def outdated(record, n=None, ctx=None) -> bool:
    """Whether the energy-hub study ``record`` holds reliability figures that a
    later correction may change. ``n`` is the network the study read
    (``study_state.corrected_since`` checks that it still is); None when it is
    not at hand, which proves nothing (and shows no name clash). ``ctx``: its
    project, whose settings can name a unit size too."""
    if not isinstance(record, dict) or record.get("study") != "eh_study":
        return False
    # Beside `ENGINE_REVISION`, the one place that holds this correction's number.
    if _made_with(record) < 17 and record.get("report") is not None and name_clash(n):
        return True
    if _made_with(record) < 18 and _cap_shared_evenly(record.get("report"), n):
        return True
    if not _has_mc_figures(record.get("report")):
        return False
    return ends_changed(record) or _calculation_corrected(record, n, ctx)


def _cap_shared_evenly(report, n) -> bool:
    """Whether a weak-grid study shared its cap evenly between import Links of different size. Even where the same
    arrives with all of them working, what is left after one fails differs."""
    if not isinstance(report, dict) or report.get("archetype") != "weak_flexible":
        return False
    if n is None:
        return True
    from models.energy_hub import default_weak_flexible_pack
    from services.adequacy.archetypes import select_import_links

    try:
        links = select_import_links(n, default_weak_flexible_pack().import_overlay)
        return len({float(n.links.at[lk, "p_nom"]) for lk in links}) > 1
    except Exception:  # noqa: BLE001  unreadable: any doubt marks it
        return True


def loop_outdated(loop: dict, ctx) -> bool:
    """Whether a sizing loop that a run kept says "met" from before the loops counted all that can fail on this site
    (E4-13, E4-22): feeders, branches without a second way, the grid behind an import, groups and windows."""
    if loop.get("status") != "met" or _made_with(loop) >= 20:
        return False
    try:
        from services.adequacy.link_supply import loop_scope
        from services.adequacy.ram_inputs import maintenance_note, not_modelled_note
        from services.adequacy.single_feeds import rates

        n = ctx.network
        scope = loop_scope(n)
        return bool(
            scope.critical_feeders
            or any(m.model != "islanded" for m in scope.link_models)
            or any(rates(n, scope).values())
            or not_modelled_note(ctx.storage_dir)
            or maintenance_note(ctx.storage_dir)
        )
    except Exception:  # noqa: BLE001  unreadable proves nothing
        return True


def cause_text(record, n=None, ctx=None) -> str:
    """Why a study that ``outdated`` marks may be wrong; the calculation goes first where both changed.
    ``n`` and ``ctx`` as in ``outdated``."""
    if ends_changed(record) and not _calculation_corrected(record, n, ctx):
        return RANGE_TEXT
    report = record.get("report") if isinstance(record, dict) else None
    if (
        isinstance(report, dict)
        and _made_with(record) < 6
        and _may_have_passed(report)
        and _stage_count(report) != 1
    ):
        return f"{CORRECTED_TEXT} {STAGES_TEXT}"
    return CORRECTED_TEXT


def _made_with(record: dict) -> int:
    """The revision the study was made with; 0 when the record does not say."""
    made_with = record.get(ENGINE_KEY)
    return made_with if isinstance(made_with, int) else 0


def _calculation_corrected(record: dict, n, ctx=None) -> bool:
    made = _made_with(record)
    if made >= ENGINE_REVISION:
        return False
    report = record["report"]
    return (
        (made < 2 and not _proved(_unaffected, n))
        or (
            made < 8 and n is not None and (_plants_split(n, ctx) or _table_averaged(n))
        )
        or (made < 5 and n is not None and _loads_read_differently(n))
        or (made < 12 and _has_verdict(report))
        or (made < 9 and _has_critical_feeders(report))
        # After ``_has_verdict``: the report is readable from here on.
        or (made < 5 and _firm_grid_may_bind(report, n))
        or (made < 7 and (_battery_rule_may_matter(n) or _joins_links(n)))
        or (made < 10 and not _proved(_no_run_up, n))
        or (made < 13 and not _proved(_reach_does_not_matter, n))
        or (made < 14 and not _proved(_every_load_is_connected, n))
        # The one place beside `ENGINE_REVISION` that holds this correction's number.
        or (made < 15 and _units_moved(report, n))
        or (made < 16 and n is not None and _battery_order_may_matter(n))
        or (made < 19 and not _proved(_every_set_starts, n))
        or (made < 20 and _may_have_passed(report) and not _proved(_no_rated_branch, n))
    )


def _units_moved(report, n) -> bool:
    """Whether the plan has a unit that an older study had in other periods than the solve. Without the network,
    whether the study may be of a plan with several periods."""
    if n is None:
        return (
            not isinstance(report, dict)
            or report.get("period_basis") != "single_period"
        ) and _stage_count(report) != 1
    from services.period_utils import reads_otherwise

    try:
        return reads_otherwise(n)
    except Exception:  # noqa: BLE001  unreadable proves nothing
        return True


def battery_cause(record, n) -> str:
    """The battery rule's own sentence for a study that ``outdated`` marks, where it is a cause on network ``n``; else
    "". Beside ``cause_text``: it is about the network's batteries as they are now."""
    if n is None or _made_with(record) >= 7 or not _battery_rule_may_matter(n):
        return ""
    return BATTERY_TEXT


def _loads_read_differently(n) -> bool:
    from services.carrier_kind import reads_differently

    try:
        return reads_differently(n)
    except Exception:  # noqa: BLE001  unreadable: any doubt marks it
        return True


def _plants_split(n, ctx) -> bool:
    """Whether a plant that can fail may stand for several units."""
    from services.adequacy.island_config import project_island
    from services.adequacy.occurrence import resolve_outage_params
    from services.adequacy.unit_sizes import known_sizes

    try:
        cfg = (getattr(ctx, "solver_state", None) or {}).get("solver_config")
        island = project_island(getattr(ctx, "storage_dir", None))
        for component, frame in (("Generator", "generators"), ("Link", "links")):
            rows = getattr(n, frame)
            params = resolve_outage_params(n, frame)
            for name in rows.index[
                (params["source"] != "missing") & (params["rate"] > 0.0)
            ]:
                known = known_sizes(n, component, name, cfg, island)
                if known and (
                    bool(rows.at[name, "p_nom_extendable"])
                    or min(known) < float(rows.at[name, "p_nom"])
                ):
                    return True
    except Exception:  # noqa: BLE001  unreadable: any doubt marks it
        return True
    return False


def _table_averaged(n) -> bool:
    """Whether the outage table took some plants at their average output before revision 8."""
    from services.adequacy.copt import K_EXACT, fleet_and_residual, split_fleet

    try:
        # How many plants there are does not depend on their unit sizes.
        units = fleet_and_residual(n, keep_zero_capacity=True, island=None)[0]
        return len(split_fleet(units).mixed) > K_EXACT
    except Exception:  # noqa: BLE001  unreadable: any doubt marks it
        return True


def battery_note_field(n, text: str) -> dict:
    """``{"battery_note": text}`` for a result on ``n`` that counts the batteries another way than the reliability
    simulation; ``{}`` where that rule changes nothing (no battery, or no connection)."""
    return (
        {"battery_note": text} if n is not None and _battery_rule_may_matter(n) else {}
    )


def _reach_does_not_matter(n) -> bool:
    from services.adequacy.link_supply import reach_matters

    return not reach_matters(n)


def _every_load_is_connected(n) -> bool:
    from services.adequacy.archetypes import unconnected_refusal

    return unconnected_refusal(n) is None


def _every_set_starts(n) -> bool:
    from services.adequacy.start_failures import sets_of

    return not sets_of(n)


def corrected_fields(payload) -> dict:
    """The keys ``study_state.corrected_since_field`` put on ``payload`` (a
    study's wire record), for a payload built from it; ``{}`` without them."""
    keys = ("corrected_since_study", "corrected_since_text")
    return {k: payload[k] for k in keys if k in (payload or {})}


def _battery_rule_may_matter(n) -> bool:
    if n is None:
        return True
    try:
        return _counts_a_battery(n) and _has_a_connection(n)
    except Exception:  # noqa: BLE001  unreadable proves nothing
        return True


def _battery_order_may_matter(n) -> bool:
    """Whether the site has several batteries that serve hours, one of them with a control, and a connection."""
    try:
        named = [
            str(x).strip().casefold() == "automatic"
            for frame in (n.storage_units, n.stores)
            if "relief_control" in frame
            for x in frame["relief_control"]
        ]
        return any(named) and _batteries(n) > 1 and _has_a_connection(n)
    except Exception:  # noqa: BLE001  unreadable: any doubt marks it
        return True


def _joins_links(n) -> bool:
    """Whether several Links are one connection, which fail together from revision 7 on."""
    from services.adequacy.grid_connection import connection_groups

    groups = connection_groups(n, n.links.index)
    return len(set(groups.values())) < len(groups)


def _counts_a_battery(n) -> bool:
    return _batteries(n) > 0


def _batteries(n) -> int:
    """How many storages serve hours."""
    from services.solver import bess_roles
    from services.solver.storage_inventory import SPLIT, list_storages

    n.storage_units, n.stores  # noqa: B018  an unreadable network raises here
    return sum(
        bess_roles.hourly_credit(
            bess_roles.store_role(n.stores, e.name)
            if e.layout == SPLIT
            else bess_roles.role_of(n.storage_units, e.name)
        )
        for e in list_storages(n)
    )


def _has_a_connection(n) -> bool:
    from services.adequacy.grid_connection import unknown_causes
    from services.adequacy.link_supply import loop_scope

    scope = loop_scope(n)
    return bool(unknown_causes(n, scope)) or any(
        m.cap_mw_max > 0.0 for m in scope.link_models
    )


def _has_mc_figures(report) -> bool:
    """False only when the report shows that it holds none. A record travels
    with the project's files, so any part of it may be unreadable; then it may
    hold some."""
    if report is None:
        return False
    if not isinstance(report, dict) or report.get("mc_lole_h") is not None:
        return True
    pipeline = report.get("pipeline")
    if pipeline is None:
        return False
    stages = pipeline.get("stages") if isinstance(pipeline, dict) else pipeline
    if stages is None:
        return False
    return not isinstance(stages, list) or any(
        not isinstance(s, dict)
        or (s.get("stage") in _MC_STAGES and s.get("status") in ("run", "aborted"))
        for s in stages
    )


def _may_have_passed(report) -> bool:
    """Whether the certification said "pass"; a damaged one that cannot be read may have."""
    return _verdict_of(report) in ("pass", _UNREADABLE)


def _has_verdict(report) -> bool:
    """Whether the certification judged a goal; a damaged one that cannot be read may have."""
    return _verdict_of(report) is not None


_UNREADABLE = object()


def _verdict_of(report):
    """The certification's stored word, None without one, ``_UNREADABLE`` in a damaged report."""
    part = report
    for key in ("sections", "certification", "payload", "verdict"):
        if part is None:
            return None
        if not isinstance(part, dict):
            return _UNREADABLE
        part = part.get(key)
    return part


def _stage_count(report: dict) -> int | None:
    """How many stages the certification lists; None when it does not say, or is damaged."""
    part = report
    for key in ("sections", "certification", "payload", "by_period"):
        part = part.get(key) if isinstance(part, dict) else None
    by_period = part
    return len(by_period) if isinstance(by_period, dict) and by_period else None


def _has_critical_feeders(report) -> bool:
    """Whether the certification lists feeders of a must-stay-on bus; only
    asked where its payload was readable (``_has_verdict``)."""
    part = report
    for key in ("sections", "certification", "payload"):
        part = (part or {}).get(key)
    return bool((part or {}).get("critical_feeders"))


def _firm_grid_may_bind(report, n) -> bool:
    """Whether the study's Links may have brought more than a grid without outage data has. False only when the report, or
    the open network beside it, proves otherwise. Only asked where the certification's payload was readable
    (``_may_have_passed``). It reads no solved size from the network: a study solves a copy of its own."""
    part = report
    for key in ("sections", "certification", "payload", "fleet_scope"):
        part = (part or {}).get(key)
    try:
        if part is None:  # an exploration alone stores no scope
            return n is None or len(n.links) > 0
        if part["mode"] != "hub_side":
            return False
        own = {
            lk
            for a in part.get("grid_areas") or ()
            if a["sampled"]
            for lk in a["links"]
        }
        caps = {m["name"]: float(m["cap_mw_max"]) for m in part["import_link_models"]
                if m["model"] not in ("islanded", "excluded") and m["name"] not in own}  # fmt: skip
        return bool(caps) and not (
            n is not None
            and _grid_has_enough(n, caps, {str(b) for b in part["excluded_buses"]})
        )
    except Exception:  # noqa: BLE001  unreadable proves nothing
        return True


def _grid_has_enough(n, caps: dict, grid_buses: set) -> bool:
    """Whether fixed generators on each grid side give, in every hour, at least what all its import Links bring
    together (``caps``, MW at the site). A load there proves nothing: the study may have scaled it."""
    from services.adequacy.activity import ActivityContext, period_blocks
    from services.adequacy.eh_stages import _branch_edges, _components
    from services.adequacy.slack import slack_generator_mask
    from services.carrier_kind import demand_buses

    if set(n.loads["bus"].astype(str)) & grid_buses:
        return False
    side = _components([str(b) for b in n.buses.index], _branch_edges(n, set(caps)))
    need: dict[int, float] = {}
    eff = n.get_switchable_as_dense("Link", "efficiency")
    for lk, cap in caps.items():
        (end,) = {str(n.links.at[lk, c]) for c in ("bus0", "bus1")} & grid_buses
        need[side[end]] = need.get(side[end], 0.0) + cap / min(
            float(eff[lk].min()), 1.0
        )
    gens = n.generators
    gens = gens[~slack_generator_mask(gens) & ~gens["p_nom_extendable"].astype(bool)]
    electric = demand_buses(n)
    ctx = ActivityContext(n, "generators", period_blocks(n.snapshots))
    pu = n.get_switchable_as_dense("Generator", "p_max_pu")
    have = dict.fromkeys(need, 0.0)
    for g, bus in gens["bus"].astype(str).items():
        if bus in electric and side[bus] in have:
            size, series = ctx.capacity_series(g, gens.loc[g])
            mw = pu[g].to_numpy(dtype=float) * (size if series is None else series)
            have[side[bus]] = have[side[bus]] + np.maximum(mw, 0.0)
    return all(bool(np.all(have[c] >= need[c] - 1e-9)) for c in need)


def _proved(claim, n) -> bool:
    if n is None:
        return False
    try:
        return claim(n)
    except Exception:  # noqa: BLE001  unreadable proves nothing
        return False


def _unaffected(n) -> bool:
    return _step_h(n) is None and _whole_mw(n)


def _no_rated_branch(n) -> bool:
    """No branch inside the site that nothing else counts has outage data (``single_feeds``)."""
    from services.adequacy.link_supply import loop_scope
    from services.adequacy.single_feeds import rates

    return all(q is None for q in rates(n, loop_scope(n)).values())


def _no_run_up(n) -> bool:
    """No storage, or every period's hours are a year or only themselves."""
    from types import SimpleNamespace

    from services.adequacy.activity import period_blocks
    from services.adequacy.run_up import repeated

    if not len(n.storage_units) and not len(n.stores):
        return True
    weights = n.snapshot_weightings["generators"].to_numpy(dtype=float)
    hours = SimpleNamespace(
        periods=period_blocks(n.snapshots), weights=weights, step_h=_step_h(n)
    )
    return not any(repeated(hours))


def _step_h(n):
    from services.adequacy.activity import period_blocks
    from services.adequacy.mc import step_clock

    weights = n.snapshot_weightings["stores"].to_numpy(dtype=float)
    return step_clock(n.snapshots, weights, period_blocks(n.snapshots))[0]


def _whole_mw(n) -> bool:
    """Every generator with outage data has a fixed, whole size in every hour,
    and there is no Link: an import is scaled by its efficiency and capped by
    the grid's surplus, with outage data or without, so its size does not show
    what was summed."""
    from services.adequacy.occurrence import resolve_outage_params

    if len(n.links):
        return False
    rate = resolve_outage_params(n, "generators")["rate"]
    gens = n.generators.loc[rate.notna()]
    if gens["p_nom_extendable"].astype(bool).any():
        return False
    solved = gens["p_nom_opt"]  # PyPSA's copy of a fixed size, 0 before a solve
    if ((solved != 0) & (solved != gens["p_nom"])).any():
        return False
    pu = n.get_switchable_as_dense("Generator", "p_max_pu")[gens.index]
    mw = pu.to_numpy(dtype=float) * gens["p_nom"].to_numpy(dtype=float)
    return bool(np.all(np.isfinite(mw)) and np.all(mw == np.round(mw)))
