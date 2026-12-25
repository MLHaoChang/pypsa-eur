# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""A built asset that no owner entry names (DC study chain 61): the investment case reads an owner's purchases from the
asset owners, so it leaves this one out. The case says so in a flag, and the exports say the flag in words (the page's
are `financeModel.ts` `withoutOwnerWords`)."""

from __future__ import annotations

from collections.abc import Iterable

BUILT_WITHOUT_OWNER = "built_without_owner"
#: Assets one sentence names before "and N more".
_NAMED = 5


def without_owner_flag(name: str, currency: str | None, cost: float | None) -> str:
    """`built_without_owner:<asset>:<currency>:<purchase cost>`; the cost is empty when it is not established."""
    return f"{BUILT_WITHOUT_OWNER}:{name}:{currency or ''}:{'' if cost is None else round(cost)}"


def without_owner_words(flags: Iterable[str]) -> str | None:
    """One sentence for all of them; None when no flag says one."""
    items = []
    for f in dict.fromkeys(flags):
        code, _, rest = f.partition(":")
        if code == BUILT_WITHOUT_OWNER and rest.count(":") >= 2:
            name, currency, cost = rest.rsplit(":", 2)      # an asset name may contain ':'
            items.append((name, f"{int(cost):,} {currency}".rstrip() if cost else None))
    if not items:
        return None
    if len(items) == 1:
        name, cost = items[0]
        left_out = f"its purchase cost of {cost}" if cost else "its purchase cost (not stated)"
        return (f"“{name}” is built but has no owner, so {left_out} is not in this investment case. "
                "Set its owner under Commercial, Parties.")
    said = [f"“{name}” ({cost or 'cost not stated'})" for name, cost in items[:_NAMED]]
    last = f"{len(items) - _NAMED} more" if len(items) > _NAMED else said.pop()
    return (f"{', '.join(said)} and {last} are built but have no owner, so their purchase costs are not in this "
            "investment case. Set their owners under Commercial, Parties.")
