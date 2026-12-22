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

Revision 3 (E4-01): the outage table no longer splits a unit whose size is not
a whole number of MW. It changes the generator outage rows (class A) and the
screening figures shown with them, the exact import figure among them, and no
Monte Carlo figure, so they have a mark of their own (``outage_rows_outdated``).
"""

from __future__ import annotations

import numpy as np

ENGINE_REVISION = 3
#: The last revision that changed the Monte Carlo's figures.
MC_REVISION = 2
ENGINE_KEY = "reliability_engine"

#: ``report_freshness``'s reason for a study this module marks.
REASON = "reliability_engine"

#: The cause in words, before what to do about it. The screens' sentences
#: (``frontend/src/utils/correctedStudy.ts``) repeat it; a test holds them
#: together.
CORRECTED_TEXT = (
    "An app update corrected the reliability calculation after the study ran."
)

#: The same for the generator outage rows alone.
OUTAGE_ROWS_TEXT = (
    "An app update corrected the generator outage figures after the study ran."
)

_MC_STAGES = ("mc_certify", "front")


def outdated(record, n=None) -> bool:
    """Whether the energy-hub study ``record`` holds Monte Carlo figures that a
    later correction may change. ``n`` is the network the study read
    (``study_state.corrected_since`` checks that it still is); None when it is
    not at hand, which proves nothing."""
    return (
        _made_before(record, MC_REVISION)
        and _has_mc_figures(record.get("report"))
        and not _holds(n, _hourly, _whole_mw)
    )


def outage_rows_outdated(record, n=None) -> bool:
    """Whether ``record`` holds generator outage rows from the table that split
    sizes which are not whole MW (revision 3); ``n`` as in ``outdated``."""
    return (
        _made_before(record, ENGINE_REVISION)
        and _has_outage_rows(record.get("report"))
        and not _holds(n, _whole_mw)
    )


def _made_before(record, revision: int) -> bool:
    if not isinstance(record, dict) or record.get("study") != "eh_study":
        return False
    made_with = record.get(ENGINE_KEY)
    return not (isinstance(made_with, int) and made_with >= revision)


def corrected_fields(payload) -> dict:
    """The keys ``study_state.corrected_since_field`` put on ``payload`` (a
    study's wire record), for a payload built from it; ``{}`` without them."""
    keys = (
        "corrected_since_study",
        "corrected_since_text",
        "outage_rows_corrected_text",
    )
    return {k: payload[k] for k in keys if k in (payload or {})}


def _has_mc_figures(report) -> bool:
    if not isinstance(report, dict):
        return False
    if report.get("mc_lole_h") is not None:
        return True
    stages = (report.get("pipeline") or {}).get("stages") or []
    return any(
        s.get("stage") in _MC_STAGES and s.get("status") in ("run", "aborted")
        for s in stages
        if isinstance(s, dict)
    )


def _has_outage_rows(report) -> bool:
    from services.reports.evidence import fmea_top_modes

    try:
        payload = report["sections"]["fmea_top"]["payload"]
    except (KeyError, TypeError):
        return False
    screening = ((payload or {}).get("class_a") or {}).get("copt_metrics") or {}
    return bool(screening.get("import_exact")) or any(
        r.get("failure_class") == "A" for r in fmea_top_modes(payload)
    )


def _holds(n, *proofs) -> bool:
    if n is None:
        return False
    try:
        return all(proof(n) for proof in proofs)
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
