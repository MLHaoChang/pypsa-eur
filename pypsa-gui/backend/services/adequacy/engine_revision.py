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
the network proves both make no difference: every step one hour, and every
sampled capacity a fixed whole number of MW. Any doubt marks it.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

ENGINE_REVISION = 2
ENGINE_KEY = "reliability_engine"

#: ``report_freshness``'s reason for a study this module marks.
REASON = "reliability_engine"

#: The cause in words, before what to do about it. The screens' sentences
#: (``frontend/src/utils/correctedStudy.ts``) start with it; a test holds them
#: together.
CORRECTED_TEXT = (
    "An app update corrected the reliability calculation after the study ran."
)

_MC_STAGES = ("mc_certify", "front")


def outdated(record, n=None) -> bool:
    """Whether the energy-hub study ``record`` holds Monte Carlo figures that a
    later correction may change. ``n`` is the network the study read; None
    when it is not at hand, which proves nothing."""
    if not isinstance(record, dict) or record.get("study") != "eh_study":
        return False
    made_with = record.get(ENGINE_KEY)
    if isinstance(made_with, int) and made_with >= ENGINE_REVISION:
        return False
    if not _has_mc_figures(record.get("report")):
        return False
    return not _unaffected(n)


def corrected_fields(payload) -> dict:
    """The keys ``study_state.corrected_since_field`` put on ``payload`` (a
    study's wire record), for a payload built from it; ``{}`` without them."""
    keys = ("corrected_since_study", "corrected_since_text")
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


def _unaffected(n) -> bool:
    if n is None:
        return False
    try:
        return _hourly(n) and _whole_mw(n)
    except Exception:  # noqa: BLE001  unreadable proves nothing
        return False


def _hourly(n) -> bool:
    from services.adequacy.mc import step_clock

    index = n.snapshots
    if isinstance(index, pd.MultiIndex):
        periods = index.get_level_values(0)
        starts = [i for i in range(len(index)) if i == 0 or periods[i] != periods[i - 1]]
        ends = [*starts[1:], len(index)]
        blocks = tuple((periods[a], a, b) for a, b in zip(starts, ends))
    else:
        blocks = (("ALL", 0, len(index)),)
    weights = n.snapshot_weightings["stores"].to_numpy(dtype=float)
    return step_clock(index, weights, blocks)[0] is None


def _whole_mw(n) -> bool:
    """Every generator with outage data has a fixed, whole size in every hour,
    and no Link has any (an import's capacity is scaled and capped on the
    way, so its size does not show what was sampled)."""
    from services.adequacy.occurrence import resolve_outage_params

    if resolve_outage_params(n, "links")["rate"].notna().any():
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

