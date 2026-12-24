# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""Which correction of the reliability figures a stored study was made with.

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

Revision 20 (E4-15): the off-grid stress and sizing take out every grid
connection at once; before, one import Link at a time. A record from before it
that holds either is spared only when the one Link it cut is, on that network,
the whole grid connection.
"""

from __future__ import annotations

import numpy as np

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

_MC_STAGES = ("mc_certify", "front")


def outdated(record, n=None) -> bool:
    """Whether the energy-hub study ``record`` holds figures that a later
    correction may change. ``n`` is the network the study read
    (``study_state.corrected_since`` checks that it still is); None when it is
    not at hand, which proves nothing."""
    if not isinstance(record, dict) or record.get("study") != "eh_study":
        return False
    made_with = record.get(ENGINE_KEY)
    if isinstance(made_with, int) and made_with >= ENGINE_REVISION:
        return False
    report = record.get("report")
    made_with = made_with if isinstance(made_with, int) else 1
    if made_with < 4 and _has_mc_figures(report):
        if _may_have_passed(report) or _has_critical_feeders(report):
            return True
        if made_with < 2 and not _unaffected(n):
            return True
    return _cut_part_of_the_grid(report, n)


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
    Link names before revision 20."""
    if not isinstance(report, dict):
        return []
    section = (report.get("sections") or {}).get("dtc")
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


def corrected_fields(payload) -> dict:
    """The keys ``study_state.corrected_since_field`` put on ``payload`` (a
    study's wire record), for a payload built from it; ``{}`` without them."""
    keys = ("corrected_since_study", "corrected_since_text")
    return {k: payload[k] for k in keys if k in (payload or {})}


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


def _has_critical_feeders(report) -> bool:
    """Whether the certification lists feeders of a must-stay-on bus; only
    asked where its payload was readable (``_may_have_passed``)."""
    part = report
    for key in ("sections", "certification", "payload"):
        part = (part or {}).get(key)
    return bool((part or {}).get("critical_feeders"))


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
