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

Revision 7 (E4-28, E4-29, E4-37): what such a bus and its Links give the hub is
limited too, and Links inside the hub that carry too little take a "pass" away.
The same studies are marked as for revisions 3 and 4.

Revision 8 (E4-35): where a week stands for the year, storage enters it as the
outages before left it (``run_up``), not full. An older study is spared only
when its network has no storage, or none of its hours stand for others.

Revision 13 (E4-38): a supply counts only while an open branch path joins it to
a load, loads that nothing open joins hold a pass back, and stores that reach
only some loads give no more than those need. An older study is marked when that
is so for some supply or load of its network
(``link_supply.reach_matters``), or when that network is not at hand.

Revision 18 (E4-52): a load that no branch joins to the hub or to the grid, or
one on a part of the site with an import of its own, used to drop out of the
certification. An older study is marked when its network has one
(``archetypes.unconnected_refusal``) or is not at hand.

Revision 19 (E4-40): a generator that burns a fuel has to start when it is
called, and may fail to, alone or with others. An older study is spared only
when its network has none that can.

Revision 25 (E4-41): what cables, transformers and converters inside the site
lose is needed on top of the demand. An older study is spared only when its
network has none that loses anything (``link_supply.losses_matter``), and no
must-stay-on bus beside generators that have to start: what such a section has
left while it is cut off no longer keeps the site from starting its own.
"""

from __future__ import annotations

import numpy as np

ENGINE_REVISION = 25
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
    made_with = record.get(ENGINE_KEY)
    if not isinstance(made_with, int):
        made_with = 1
    if made_with >= ENGINE_REVISION or not _has_mc_figures(record.get("report")):
        return False
    report = record["report"]
    return (
        (made_with < 2 and not _proved(_unaffected, n))
        or (
            made_with < 7
            and (_may_have_passed(report) or _has_critical_feeders(report))
        )
        or (made_with < 8 and not _proved(_no_run_up, n))
        or (made_with < 13 and not _proved(_reach_does_not_matter, n))
        or (made_with < 18 and not _proved(_every_load_is_connected, n))
        or (made_with < 19 and not _proved(_every_set_starts, n))
        or (made_with < 25 and not _proved(_nothing_is_lost, n))
        or (made_with < 25 and not _proved(_no_section_beside_sets, n))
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


def _nothing_is_lost(n) -> bool:
    from services.adequacy.link_supply import losses_matter

    return not losses_matter(n)


def _no_section_beside_sets(n) -> bool:
    from services.adequacy.eh_stages import _truthy

    marks = n.buses.get("eh_critical")
    return _every_set_starts(n) or marks is None or not any(map(_truthy, marks))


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


def _proved(claim, n) -> bool:
    if n is None:
        return False
    try:
        return claim(n)
    except Exception:  # noqa: BLE001  unreadable proves nothing
        return False


def _unaffected(n) -> bool:
    return _step_h(n) is None and _whole_mw(n)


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
