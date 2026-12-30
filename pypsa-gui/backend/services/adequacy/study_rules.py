# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""Which rules a finished reliability study was run under (E4-26).

A fix that changes a study's figures only in some projects adds one ``Rule`` here.
Every new study record carries the keys of all rules (``MARK``). A record without a
rule's key, in a project that the rule applies to, reads out of date with the rule's
reason (``study_state.edited_since``); every other study stays as it was."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, NamedTuple


class Rule(NamedTuple):
    key: str
    #: Whether the rule changes this study: from its record (or its report's input
    #: stamp) and the project's network, which may be None. Never raises.
    applies: Callable[[dict, Any], bool]
    #: The reason and the next step, as whole sentences.
    note: str


def staged(network, cls: str) -> set[str]:
    """The assets of ``cls`` with sizes per period: set as limits, or solved."""
    meta = getattr(network, "meta", None)
    if not isinstance(meta, dict):
        return set()
    return {
        str(name)
        for key in ("vintage_bounds", "vintage_results")
        if isinstance(meta.get(key), dict)
        for name in meta[key].get(cls) or {}
    }


def staged_links_or_stores(_record: dict, network) -> bool:
    """Whether the network holds sizes per period for a Link or a Store."""
    return bool(staged(network, "Link") or staged(network, "Store"))


def _outage_data(network, *components: str):
    """Each component's outage data as a study reads it."""
    from services.adequacy.occurrence import resolve_outage_params

    for component in components:
        df = getattr(network, component, None)
        if df is None or df.empty:
            continue
        try:
            yield resolve_outage_params(network, component)
        except Exception:  # noqa: BLE001 - a frame no study can read has no study
            continue


def _sampled_outages(network):
    """``(rate, repair hours)`` of every unit, Link and common outage of a Link and its grid."""
    import pandas as pd

    for found in _outage_data(network, "generators", "links"):
        yield from zip(found["rate"], found["mttr_hours"])
    links = getattr(network, "links", None)
    if links is not None and "common_mode_rate" in links.columns:
        hours = links.get(
            "common_mode_mttr_hours", pd.Series(float("nan"), links.index)
        )
        yield from zip(
            pd.to_numeric(links["common_mode_rate"], errors="coerce"),
            pd.to_numeric(hours, errors="coerce"),
        )


def link_ranking_may_differ(record: dict, network) -> bool:
    """Whether the study ranked link outages and the sweep could pick other links
    in this project now: one with outage data is sized by a solve (the old sweep
    read the entered size), or has no capacity because it is not active."""
    from services.adequacy import sweep

    try:
        if not isinstance(
            record["report"]["sections"]["fmea_top"]["payload"]["rows"], list
        ):
            return False
        return any(
            reason == sweep.LEFT_OUT_INACTIVE
            or bool(network.links.at[name, "p_nom_extendable"])
            for name, _row, reason in sweep._links_with_outage_data(network)
        )
    except Exception:  # noqa: BLE001  no ranking, or a network that cannot be read
        return False


def own_repair_time_alone(_record: dict, network) -> bool:
    """Whether an asset whose outages a study draws has a usable repair time of its own
    beside the library's rate (E4-30). A storage has none: a study takes its rate as a loss."""
    return any(
        (
            (found["source"] == "carrier_default")
            & (found["mttr_source"] == "asset")
            & (found["rate"] > 0)
        ).any()
        for found in _outage_data(
            network, "generators", "links", "lines", "transformers"
        )
    )


def rate_without_repair_time(_record: dict, network) -> bool:
    """Whether a unit, a Link or a Link's common outage has a rate above 0 and no usable repair time
    (E4-12): a study took its outages as one hour long, or left them out."""
    from services.adequacy.occurrence import missing_repair_time

    return any(
        missing_repair_time(rate, hours) for rate, hours in _sampled_outages(network)
    )


def repair_shorter_than_a_step(_record: dict, network) -> bool:
    """Whether a unit, a Link or a Link's common outage with a rate above 0 is repaired in less than the
    longest time step (E4-12): a simulation stretched each outage to a step and made as many fewer of them."""
    from services.adequacy.activity import period_blocks
    from services.adequacy.mc import step_clock

    snapshots = getattr(network, "snapshots", ())
    if not len(snapshots):
        return False
    weights = (
        network.snapshot_weightings["stores"].reindex(snapshots).to_numpy(dtype=float)
    )
    steps, _clock = step_clock(snapshots, weights, period_blocks(snapshots))
    longest = 1.0 if steps is None else float(max(steps))
    return any(
        rate > 0 and 0 < hours < longest for rate, hours in _sampled_outages(network)
    )


STAGED = "staged_links_and_stores"
NO_REPAIR_TIME = "outage_rate_without_a_repair_time"
SHORT_REPAIR = "repair_shorter_than_a_step"
REPAIR_TIME = "own_repair_time_beside_the_library_rate"

RULES: tuple[Rule, ...] = (
    Rule(
        STAGED,
        staged_links_or_stores,
        "An app update now counts links and stores built in stages from their own build year. "
        "This study ran before it, so its early periods can show too few hours of unserved load. "
        "Run the study again.",
    ),
    Rule(
        REPAIR_TIME,
        own_repair_time_alone,
        "An app update now uses the repair time of an asset that has no outage rate of its own. "
        "This study ran before it, with the library's repair time, so its hours of unserved load "
        "can be too low or too high. Run the study again.",
    ),
    Rule(
        NO_REPAIR_TIME,
        rate_without_repair_time,
        "An app update now asks for a repair time beside every outage rate. This study ran before it. "
        "Where the repair time was missing, it took each outage as one hour long, or an import as never "
        "failing, so it can show too few hours of unserved load. Enter the repair times and run the study again.",
    ),
    Rule(
        SHORT_REPAIR,
        repair_shorter_than_a_step,
        "Since an app update, an asset with short repairs fails as often as you entered. "
        "This study ran before it. Where a repair is shorter than a time step, it counted too few "
        "outages, so it can show too few hours of unserved load. Run the study again.",
    ),
    Rule(
        "link_sweep_solved_size",
        link_ranking_may_differ,
        "An app update changed which links the outage ranking covers: links sized by "
        "the solver are now included, and links with no capacity or not active are "
        "left out. This study ran before it, so its list of link risks can be wrong. "
        "Run the study again.",
    ),
)

KEY = "study_rules"


def mark() -> dict[str, list[str]]:
    """What a study record carries when the study starts."""
    return {KEY: [r.key for r in RULES]}


def outdated(carrier: dict, network) -> Rule | None:
    """The first rule that `carrier` (a study record or a report's input stamp) is
    from before and that applies to it; None when there is none."""
    known = carrier.get(KEY) or ()
    return next(
        (r for r in RULES if r.key not in known and r.applies(carrier, network)), None
    )
