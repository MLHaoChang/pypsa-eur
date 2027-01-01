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
    from services.adequacy.occurrence import resolve_outage_params

    for component in ("generators", "links", "lines", "transformers"):
        df = getattr(network, component, None)
        if df is None or df.empty or "mttr_hours" not in df.columns:
            continue
        try:
            found = resolve_outage_params(network, component)
        except Exception:  # noqa: BLE001 - a frame no study can read has no study
            continue
        if (
            (found["source"] == "carrier_default")
            & (found["mttr_source"] == "asset")
            & (found["rate"] > 0)
        ).any():
            return True
    return False


def sweep_of_a_name_clash(record: dict, network) -> bool:
    """Whether a contingency sweep (its record holds rows and no report) ran on a
    project where a load is named like a bus of another kind (E4-50)."""
    from services.adequacy.metrics import name_clash

    return (
        isinstance(record.get("rows"), list)
        and "report" not in record
        and name_clash(network)
    )


STAGED = "staged_links_and_stores"
REPAIR_TIME = "own_repair_time_beside_the_library_rate"
SWEEP_BUS_BY_NAME = "sweep_bus_named_like_a_load"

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
        "link_sweep_solved_size",
        link_ranking_may_differ,
        "An app update changed which links the outage ranking covers: links sized by "
        "the solver are now included, and links with no capacity or not active are "
        "left out. This study ran before it, so its list of link risks can be wrong. "
        "Run the study again.",
    ),
    Rule(
        SWEEP_BUS_BY_NAME,
        sweep_of_a_name_clash,
        "An app update corrected the unserved energy of a project in which a load is "
        "named like a bus: the sweep could count a bus that carries no electricity, "
        "or leave out one that does. This sweep ran before it. Run the sweep again.",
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
