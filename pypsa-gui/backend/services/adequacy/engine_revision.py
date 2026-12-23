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

Revision 5 (E4-13): the Monte Carlo run and both sizing loops count the grid's
own units and the feeders of loads that must stay on, and nothing says a goal is
met while a load's only feed is left out. It only takes a "met" away: an older
study that says "pass" is marked where such a feed is left out, and an older
loop's "met", which a run keeps, is no evidence unless its network has none of
the three (``loop_outdated``).
"""

from __future__ import annotations

import numpy as np

ENGINE_REVISION = 5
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
    """Whether the energy-hub study ``record`` holds Monte Carlo figures that a
    later correction may change. ``n`` is the network the study read
    (``study_state.corrected_since`` checks that it still is); None when it is
    not at hand, which proves nothing."""
    if not isinstance(record, dict) or record.get("study") != "eh_study":
        return False
    made_with = _made_with(record)
    if made_with >= ENGINE_REVISION:
        return False
    if not _has_mc_figures(record.get("report")):
        return False
    if made_with < 2 and not _unaffected(n):
        return True
    return _may_have_passed(record["report"]) and not _every_feed_counted(n)


def loop_outdated(loop: dict, n) -> bool:
    """Whether a kept record of a sizing loop says "met" without the outages that
    revision 5 counts. ``n``: the network the loop ran on."""
    if loop.get("status") != "met" or _made_with(loop) >= 5:
        return False
    try:
        from services.adequacy.site_shortfall import loop_site

        site = loop_site(n, None)
    except Exception:  # noqa: BLE001  unreadable proves nothing
        return True
    rated = any(f["has_rate"] for f in site.uncounted)
    return site.zonal is not None or bool(site.feeders) or rated


def _made_with(record: dict) -> int:
    made_with = record.get(ENGINE_KEY)
    return made_with if isinstance(made_with, int) else 0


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


def _may_have_passed(report: dict) -> bool:
    """Whether the certification says "pass"; a damaged one that cannot be read may have."""
    part = report
    for key in ("sections", "certification", "payload"):
        part = part.get(key)
        if part is None:
            return False
        if not isinstance(part, dict):
            return True
    return part.get("verdict") == "pass"


def _every_feed_counted(n) -> bool:
    if n is None:
        return False
    try:
        from services.adequacy.link_supply import loop_scope

        return not any(f["has_rate"] for f in loop_scope(n).uncounted_feeds)
    except Exception:  # noqa: BLE001  unreadable proves nothing
        return False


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
