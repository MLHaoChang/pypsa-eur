# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""Which studies read the sizes of links and stores built in stages (E4-26).

A Link or a Store with a size per period used to count in full from the first
stage. A study finished before that was fixed carries no mark; where the project
holds such sizes, it reads out of date. Every other project's study stays as it was."""

from __future__ import annotations

KEY = "stage_sizes_rule"
RULE = 1
#: What a study record or a report stamp carries from this rule on.
MARK = {KEY: RULE}
NOTE = (
    "Links and stores built in stages are now counted from their own build year. "
    "Run the study again."
)


def in_use(network) -> bool:
    """Whether the network holds sizes per period for a Link or a Store: set as
    limits, or solved."""
    meta = getattr(network, "meta", None)
    if not isinstance(meta, dict):
        return False
    return any(
        isinstance(meta.get(key), dict) and bool(meta[key].get(cls))
        for key in ("vintage_bounds", "vintage_results")
        for cls in ("Link", "Store")
    )


def note(carrier, network) -> str | None:
    """``NOTE`` when `carrier` (a record or a stamp) is from before the rule and
    the network has such sizes; None otherwise."""
    if carrier.get(KEY) == RULE or not in_use(network):
        return None
    return NOTE
