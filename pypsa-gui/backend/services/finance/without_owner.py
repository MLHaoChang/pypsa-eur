# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""A built asset that no owner entry names (DC study chain 61): the investment case reads an owner's purchases from the
asset owners, so it leaves this one out. The case says so in a flag; the workbooks, the Word report and the assistant
say the flag in the page's own sentence (`financeModel.ts` `withoutOwnerWords`; `builtWithoutOwner.json` pins both)."""

from __future__ import annotations

from collections.abc import Iterable

BUILT_WITHOUT_OWNER = "built_without_owner"
#: Assets one sentence names before "and N more".
_NAMED = 5


def without_owner_flag(name: str, currency: str | None, cost: float | None) -> str:
    """`built_without_owner:<asset>:<currency>:<purchase cost>`; the cost is empty when it is not established."""
    return f"{BUILT_WITHOUT_OWNER}:{name}:{currency or ''}:{'' if cost is None else round(cost)}"


def without_owner_words(flags: Iterable[str] | None) -> str | None:
    """One sentence for all of them and what to set; None when no flag says one."""
    from services.reports.chapters import fmt_money_short

    items = []
    for f in dict.fromkeys(flags or ()):
        code, _, rest = str(f).partition(":")
        if code == BUILT_WITHOUT_OWNER and rest.count(":") >= 2:
            name, currency, cost = rest.rsplit(":", 2)  # an asset name may contain ':'
            label = name.removeprefix("campus:").replace("_", " ").replace("#", " #")
            items.append(
                (f"“{label}”", fmt_money_short(float(cost), currency) if cost else None)
            )
    if not items:
        return None
    if len(items) == 1:
        name, cost = items[0]
        why = (
            f"{name} is built but has no owner set, so its purchase cost of {cost} is not in this investment case."
            if cost
            else f"{name} is built but has no owner set and no purchase cost entered, so this investment "
            "case leaves out what it cost to buy."
        )
        its = "its"
    else:
        said = [
            f"{name} ({cost or 'no purchase cost entered'})"
            for name, cost in items[:_NAMED]
        ]
        last = f"{len(items) - _NAMED} more" if len(items) > _NAMED else said.pop()
        why = (
            f"{', '.join(said)} and {last} are built but have no owner set, so their purchase costs are not in this "
            "investment case."
        )
        its = "their"
    return (
        f"{why} Choose {its} owner under Commercial, Parties, Asset owners, then check {its} COD and degradation "
        "in the finance inputs."
    )
