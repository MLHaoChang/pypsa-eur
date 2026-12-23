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


STAGED = "staged_links_and_stores"

RULES: tuple[Rule, ...] = (
    Rule(
        STAGED,
        staged_links_or_stores,
        "An app update now counts links and stores built in stages from their own build year. "
        "This study ran before it, so its early periods can show too few hours of unserved load. "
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
