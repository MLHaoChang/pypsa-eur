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
Like revision 3 it can only take a "pass" away.

Revision 15 (E4-42): the site's gas supply line can fail, and machines on gas give nothing where the supplier may cut
it. The hours of a site with such machines change, so its older study is marked whatever it says.

Revision 28: a "pass" of a load behind several feeders is not decided while they may fail together
(``feeder_pairs``). It can only take a "pass" away.

Beside the revisions: a study made with an assumed range (``assumed_ranges``)
is marked when an update changed one of the ends it used, and only then.
"""

from __future__ import annotations

import numpy as np

from services.adequacy.assumed_ranges import ends_changed
from services.adequacy.gas_line import on_gas

ENGINE_REVISION = 28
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

_MC_STAGES = ("mc_certify", "front")


def outdated(record, n=None) -> bool:
    """Whether the energy-hub study ``record`` holds Monte Carlo figures that a
    later correction may change. ``n`` is the network the study read
    (``study_state.corrected_since`` checks that it still is); None when it is
    not at hand, which proves nothing."""
    if not isinstance(record, dict) or record.get("study") != "eh_study":
        return False
    if not _has_mc_figures(record.get("report")):
        return False
    return ends_changed(record) or _calculation_corrected(record, n)


def cause_text(record, n=None) -> str:
    """Why a study that ``outdated`` marks may be wrong; the calculation goes first where both changed.
    ``n`` as in ``outdated``."""
    if ends_changed(record) and not _calculation_corrected(record, n):
        return RANGE_TEXT
    return CORRECTED_TEXT


def _calculation_corrected(record: dict, n) -> bool:
    made_with = record.get(ENGINE_KEY)
    if isinstance(made_with, int) and made_with >= ENGINE_REVISION:
        return False
    made_with = made_with if isinstance(made_with, int) else 0
    if made_with < 5 and _may_have_passed(record["report"]):
        return True
    if made_with < 15 and _may_have_gas(n):
        return True
    if (
        made_with < 28
        and _may_have_passed(record["report"])
        and _has_several_feeders(record["report"])
    ):
        return True
    if made_with < 4 and _has_critical_feeders(record["report"]):
        return True
    return made_with < 2 and not _unaffected(n)


def _may_have_gas(n) -> bool:
    """Whether a machine of ``n`` makes electricity from piped gas; a network that is not there or cannot be read may."""
    try:
        return n is None or bool(on_gas(n))
    except Exception:  # noqa: BLE001 - any doubt marks the study
        return True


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


def _has_several_feeders(report) -> bool:
    """Whether a must-stay-on load of the certification has more than one feeder; rows that cannot be read may."""
    part = report
    for key in ("sections", "certification", "payload"):
        part = (part or {}).get(key)
        if part is not None and not isinstance(part, dict):
            return True
    rows = (part or {}).get("critical_feeders")
    if not rows:
        return False
    try:
        return any(len(r["feeders"]) > 1 for r in rows)
    except (TypeError, KeyError):
        return True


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
