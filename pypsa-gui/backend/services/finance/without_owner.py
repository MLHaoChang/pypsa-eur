# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""A built asset that no owner entry names (DC study chain 61): the investment case reads an owner's purchases from the
asset owners, so it leaves this one out. The case says so in a flag; the workbooks, the Word report and the assistant
say the flag in the page's own sentence (`financeModel.ts` `withoutOwnerWords`; `builtWithoutOwner.json` pins both).

The site the case compares with keeps the asset too, so what it saves or earns is on both sides and drops out of the
project and equity figures. The lifecycle-cost NPV is on the total cash: it holds that and lacks the cost alone."""

from __future__ import annotations

from collections.abc import Iterable

BUILT_WITHOUT_OWNER = "built_without_owner"
#: The same in a case that compares with no site (its owner is not the site party): the savings are not on two sides.
BUILT_WITHOUT_OWNER_TOTAL = "built_without_owner_total"
#: Assets one sentence names before "and N more".
_NAMED = 5


def without_owner_flag(
    name: str, currency: str | None, cost: float | None, *, compared: bool = True
) -> str:
    """`built_without_owner:<asset>:<currency>:<purchase cost>`; the cost is empty when it is not established.
    ``compared``: the case compares with the site without the investment."""
    code = BUILT_WITHOUT_OWNER if compared else BUILT_WITHOUT_OWNER_TOTAL
    return f"{code}:{name}:{currency or ''}:{'' if cost is None else round(cost)}"


def without_owner_words(flags: Iterable[str] | None) -> str | None:
    """One sentence for all of them and what to set; None when no flag says one."""
    from services.reports.chapters import fmt_money_short

    items, compared = [], True
    for f in dict.fromkeys(flags or ()):
        code, _, rest = str(f).partition(":")
        if (
            code in (BUILT_WITHOUT_OWNER, BUILT_WITHOUT_OWNER_TOTAL)
            and rest.count(":") >= 2
        ):
            name, currency, cost = rest.rsplit(":", 2)  # an asset name may contain ':'
            compared = compared and code == BUILT_WITHOUT_OWNER
            label = name.removeprefix("campus:").replace("_", " ").replace("#", " #")
            items.append(
                (f"“{label}”", fmt_money_short(float(cost), currency) if cost else None)
            )
    if not items:
        return None
    if len(items) == 1:
        name, cost = items[0]
        built = (
            f"{name} is built but has no owner set. This investment case leaves out its purchase cost of {cost}."
            if cost
            else f"{name} is built but has no owner set and no purchase cost entered. This investment case leaves out "
            "what it cost to buy."
        )
        its, does = "its", "it saves or earns"
    else:
        said = [
            f"{name} ({cost or 'no purchase cost entered'})"
            for name, cost in items[:_NAMED]
        ]
        last = f"{len(items) - _NAMED} more" if len(items) > _NAMED else said.pop()
        built = (
            f"{', '.join(said)} and {last} are built but have no owner set. This investment case leaves out their "
            "purchase costs."
        )
        its, does = "their", "they save or earn"
    both = (
        f" The project and equity NPV and IRR also leave out what {does}, so they can be too low or too high."
        if compared
        else ""
    )
    return (
        f"{built}{both} Choose {its} owner in Commercial & parties, under Parties, Asset owners, then check {its} start date (COD) "
        "and degradation in the finance inputs."
    )
