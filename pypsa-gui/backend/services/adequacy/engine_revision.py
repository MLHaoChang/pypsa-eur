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

Its latest correction, ``_GRID_LOSS`` (E4-15): the off-grid stress and sizing
take out every grid connection at once; before, one import Link at a time. A
record from before it that holds either is spared only when the one Link it cut
is, on that network, the whole grid connection.
"""

from __future__ import annotations

import numpy as np

from services.adequacy.assumed_ranges import ends_changed

#: The revision of E4-15, named here only.
_GRID_LOSS = 12
ENGINE_REVISION = _GRID_LOSS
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
    """Whether the energy-hub study ``record`` holds figures that a later
    correction may change. ``n`` is the network the study read
    (``study_state.corrected_since`` checks that it still is); None when it is
    not at hand, which proves nothing. ``ctx``: its project, whose settings can
    name a unit size too."""
    if not isinstance(record, dict) or record.get("study") != "eh_study":
        return False
    if _has_mc_figures(record.get("report")) and ends_changed(record):
        return True
    return _calculation_corrected(record, n, ctx)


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
    report = record.get("report")
    if _has_mc_figures(report) and _monte_carlo_corrected(record, n, ctx):
        return True
    return made < _GRID_LOSS and _cut_part_of_the_grid(report, n)


def _monte_carlo_corrected(record: dict, n, ctx) -> bool:
    made = _made_with(record)
    if made < 8 and n is not None and (_plants_split(n, ctx) or _table_averaged(n)):
        return True
    if made < 5 and n is not None and _loads_read_differently(n):
        return True
    if made < 9 and (
        _may_have_passed(record["report"]) or _has_critical_feeders(record["report"])
    ):
        return True
    if made < 5 and _firm_grid_may_bind(record["report"], n):
        return True
    if made < 7 and (_battery_rule_may_matter(n) or _joins_links(n)):
        return True
    return made < 2 and not _unaffected(n)


def _cut_part_of_the_grid(report, n) -> bool:
    """Whether the off-grid stress or sizing of ``report`` may have left a grid
    connection in service: it cut several Links one at a time, or one that is
    not the whole grid connection of ``n``."""
    cut = _links_cut(report)
    if not cut:
        return False
    if len(cut) > 1 or n is None:
        return True
    from services.adequacy.dtc import islanding_cases

    try:
        cases = islanding_cases(n, cut)
        return [c.links for c in cases if c.kind == "grid_loss"] != [tuple(cut)]
    except Exception:  # noqa: BLE001  unreadable proves nothing
        return True


def _links_cut(report) -> list[str]:
    """The contingencies of a report's off-grid stress and sizing, which were
    Link names before this revision."""
    if not isinstance(report, dict):
        return []
    sections = report.get("sections")
    section = sections.get("dtc") if isinstance(sections, dict) else None
    payload = section.get("payload") if isinstance(section, dict) else None
    tables = (
        [payload, *(payload.get(k) for k in ("stress", "planning"))]
        if isinstance(payload, dict)
        else []
    )
    names = [
        str(row.get("contingency"))
        for table in tables
        if isinstance(table, dict)
        for row in table.get("contingencies") or []
        if isinstance(row, dict)
    ]
    return list(dict.fromkeys(names))


def battery_cause(record, n) -> str:
    """The battery rule's own sentence for a study that ``outdated`` marks, where it is a cause on network ``n``; else
    "". Beside ``cause_text``: it is about the network's batteries as they are now."""
    if n is None or _made_with(record) >= 7 or not _battery_rule_may_matter(n):
        return ""
    if not _has_mc_figures(record.get("report")):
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


def _joins_links(n) -> bool:
    """Whether several Links are one connection, which fail together from revision 7 on."""
    from services.adequacy.grid_connection import connection_groups

    groups = connection_groups(n, n.links.index)
    return len(set(groups.values())) < len(groups)


def _counts_a_battery(n) -> bool:
    from services.solver import bess_roles
    from services.solver.storage_inventory import SPLIT, list_storages

    n.storage_units, n.stores  # noqa: B018  an unreadable network raises here
    return any(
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
    """Whether the certification says "pass"; a damaged one that cannot be read may have."""
    part = report
    for key in ("sections", "certification", "payload", "verdict"):
        if part is None:
            return False
        if not isinstance(part, dict):
            return True
        part = part.get(key)
    return part == "pass"


def _stage_count(report: dict) -> int | None:
    """How many stages the certification lists; None when it does not say, or is damaged."""
    part = report
    for key in ("sections", "certification", "payload", "by_period"):
        part = part.get(key) if isinstance(part, dict) else None
    by_period = part
    return len(by_period) if isinstance(by_period, dict) and by_period else None


def _has_critical_feeders(report) -> bool:
    """Whether the certification lists feeders of a must-stay-on bus; only
    asked where its payload was readable (``_may_have_passed``)."""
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
    from services.adequacy.metrics import electrical_columns
    from services.adequacy.slack import slack_generator_mask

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
    electric = set(electrical_columns(n, list(n.buses.index)))
    ctx = ActivityContext(n, "generators", period_blocks(n.snapshots))
    pu = n.get_switchable_as_dense("Generator", "p_max_pu")
    have = dict.fromkeys(need, 0.0)
    for g, bus in gens["bus"].astype(str).items():
        if bus in electric and side[bus] in have:
            size, series = ctx.capacity_series(g, gens.loc[g])
            mw = pu[g].to_numpy(dtype=float) * (size if series is None else series)
            have[side[bus]] = have[side[bus]] + np.maximum(mw, 0.0)
    return all(bool(np.all(have[c] >= need[c] - 1e-9)) for c in need)


def _unaffected(n) -> bool:
    if n is None:
        return False
    try:
        return _hourly(n) and _whole_mw(n)
    except Exception:  # noqa: BLE001  unreadable proves nothing
        return False


def _hourly(n) -> bool:
    from services.adequacy.activity import period_blocks
    from services.adequacy.mc import step_clock

    weights = n.snapshot_weightings["stores"].to_numpy(dtype=float)
    return step_clock(n.snapshots, weights, period_blocks(n.snapshots))[0] is None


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
