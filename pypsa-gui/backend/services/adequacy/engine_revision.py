# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""Which correction of the reliability calculation a stored study was made with.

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

Revision 12 (E4-44; the numbers between belong to other corrections): the analytic outage table splits no size between two steps
of 1 MW any more, and the import metric's step follows the import. A study that
holds the table is marked unless its network proves that every size is a fixed
whole number of MW and that it has no Link.
"""

from __future__ import annotations

import numpy as np

ENGINE_REVISION = 12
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
#: Where a report holds the analytic outage table's figures.
_OUTAGE_TABLE = ("sections", "fmea_top", "payload", "class_a", "copt_metrics")


def outdated(record, n=None) -> bool:
    """Whether the energy-hub study ``record`` holds reliability figures that a
    later correction may change. ``n`` is the network the study read
    (``study_state.corrected_since`` checks that it still is); None when it is
    not at hand, which proves nothing."""
    if not isinstance(record, dict) or record.get("study") != "eh_study":
        return False
    made_with = record.get(ENGINE_KEY)
    if isinstance(made_with, int) and made_with >= ENGINE_REVISION:
        return False
    made_with = made_with if isinstance(made_with, int) else 1
    report = record.get("report")
    if made_with < 12 and _holds(report, *_OUTAGE_TABLE) and not _proven(n, _whole_mw):
        return True
    if made_with >= 3 or not _has_mc_figures(report):
        return False
    if _may_have_passed(report):
        return True
    return made_with < 2 and not _proven(n, _hourly, _whole_mw)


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
    return _holds(
        report, "sections", "certification", "payload", "verdict", equal="pass"
    )


def _holds(report, *path, equal=None) -> bool:
    """Whether the report has a value at ``path`` (``equal`` to this one, where
    given); a part that cannot be read may have."""
    part = report
    for key in path:
        if part is None:
            return False
        if not isinstance(part, dict):
            return True
        part = part.get(key)
    return bool(part) if equal is None else part == equal


def _proven(n, *facts) -> bool:
    """Whether the network at hand shows each of ``facts``."""
    if n is None:
        return False
    try:
        return all(fact(n) for fact in facts)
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
