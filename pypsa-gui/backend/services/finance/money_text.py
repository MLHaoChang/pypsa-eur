# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""The sentences about costs recorded in another money year or currency than the case's (MONEY-YEAR-2, -3),
one each: the page, the workbook, the printed report, the refusals and the assistant all read them here."""

from __future__ import annotations

from collections.abc import Iterable

#: Names a sentence lists before it says "and N more" (the files list them all).
MAX_NAMES = 5

#: The two fields the sentences name, as Commercial & finance labels them.
CURRENCY_YEAR = "“Currency year”"

_ITEMS = {
    "fixed_om": "yearly fixed O&M",
    "power": "power part",
    "energy": "energy part",
    "marginal_cost": "variable cost",
    "start_up_cost": "start-up cost",
    "shut_down_cost": "shut-down cost",
    "stand_by_cost": "stand-by cost",
}
_KEPT = {
    "no_money_year": "no money year is recorded",
    "no_currency": "no currency is recorded, so it is not converted",
    "no_case_year": f"the case states no {CURRENCY_YEAR}, so it is not converted",
}

TITLE_KEPT = "Costs used as recorded"


def _and(words: list[str]) -> str:
    return words[0] if len(words) == 1 else f"{', '.join(words[:-1])} and {words[-1]}"


def _first(words: list[str], every: bool = False) -> str:
    if every or len(words) <= MAX_NAMES:
        return _and(words)
    return f"{', '.join(words[:MAX_NAMES])} and {len(words) - MAX_NAMES} more"


def number(v: float) -> str:
    """A number as "1,234.5": thousands separated, at most two decimals (more for an amount below 1)."""
    if abs(v) < 1:
        return f"{v:.3g}"
    return f"{v:,.2f}".rstrip("0").rstrip(".")


def asset(name: str) -> str:
    """An asset's name as the page writes it (`financeModel.ts` `assetLabel`)."""
    return name.removeprefix("campus:").replace("_", " ").replace("#", " #")


def item(row: dict) -> str:
    words = _ITEMS.get(row["item"], row["item"].replace("_", " "))
    return f"{words} ({row['period']})" if row.get("period") else words


def years(of: Iterable[int]) -> str:
    return _and([str(y) for y in sorted(set(of))])


def rate(r: float) -> str:
    return f"{r * 100:g} %"


def title(block: dict) -> str:
    return (
        f"Costs converted to {block['to_year']} {block['currency']}"
        if block["converted"]
        else TITLE_KEPT
    )


def lead(block: dict, *, default_rate: bool = False) -> str | None:
    """What the case did with the costs it converted; None when it converted none."""
    if not block["converted"]:
        return None
    whose = "the default" if default_rate else "its"
    sized = " The sizing used the recorded costs." if block["sized_as_recorded"] else ""
    return ("These costs were recorded in another year's money. The case converts them at "
            f"{whose} capex escalation of {rate(block['rate'])} a year. The converted costs are assumed.{sized}")  # fmt: skip


def kept(row: dict, to_year: int | None = None) -> str:
    """Say why ("battery, power part: no money year is recorded") a cost was used as recorded. `to_year` is the
    case's money year: the sentence on another currency names it."""
    to = f" to {to_year} money" if to_year is not None else ""
    if row["reason"] == "variable_cost":
        why = f"recorded in {row['money_year']} money, and the case does not convert variable costs"
        return f"{asset(row['asset'])}, {item(row)}: {why}"
    why = (
        _KEPT.get(row["reason"])
        or f"priced in {row['currency']}, so it is not converted{to}"
    )
    return f"{asset(row['asset'])}, {item(row)}: {why}"


def converted(row: dict, to_year: int) -> str:
    """One converted cost in the files: both amounts, each with its money year."""
    unit = (
        f"{row['currency']} per year" if row["item"] == "fixed_om" else row["currency"]
    )
    return (
        f"{asset(row['asset'])}, {item(row)}: {number(row['amount'])} {unit} in {row['money_year']} money, "
        f"{number(row['converted'])} {unit} in {to_year} money"
        + (
            f" ({row['money_year']}, taken from its investment cost)"
            if row.get("year_from_investment")
            else ""
        )
    )


def upfront(c) -> str:
    """Say "upfront costs in 2025 EUR, converted to 2030 EUR at 2 % a year (assumed)", of a `MoneyConversion`."""
    return (
        f"upfront costs in {c.money_year} {c.currency}, converted to {c.to_year} {c.currency} "
        f"at {rate(c.rate)} a year (assumed)"
    )


def basis(money_years: Iterable[int], r: float) -> str:
    """The price basis line's addition: "Costs in 2025 money are converted at 2 % a year."."""
    return f"Costs in {years(money_years)} money are converted at {rate(r)} a year."


def other_currency(block: dict, *, every: bool = False) -> str | None:
    """The warning for costs priced in another currency than the case: the app converts none, so each counts
    as if it were in the case's. None when there is none. `every` names all the assets (the files)."""
    case = block["currency"]
    prices: dict[str, list[tuple[str, str, str]]] = {}
    for row in block["kept"]:
        if row["reason"] != "other_currency":
            continue
        of = prices.setdefault(row["asset"], [])
        if row.get("price") is not None:
            one = (number(row["price"]), str(row["currency"]), str(row["price_per"]))
            if one not in of:
                of.append(one)
    if not prices:
        return None

    def said(of, currency=None):
        return _and([f"{v} {currency or cur} {per}" for v, cur, per in of])

    if len(prices) == 1:
        ((name, of),) = prices.items()
        currency = next(
            r["currency"] for r in block["kept"] if r["reason"] == "other_currency"
        )
        counts = (
            f"{said(of)} count{'s' if len(of) == 1 else ''} as {said(of, case)}"
            if of
            else f"the amount counts as if it were in {case}"
        )
        cost = "costs" if len(of) > 1 else "cost"
        return (
            f"“{asset(name)}” has its {cost} in {currency}, but this case is in {case}. The app does not "
            f"convert currencies, so {counts}. Enter the {cost} in {case}."
        )
    names = _first(
        [
            f"“{asset(name)}”" + (f" ({said(of)})" if of else "")
            for name, of in prices.items()
        ],
        every,
    )
    return (
        f"{len(prices)} assets have their cost in another currency than this case ({case}). The app does not "
        f"convert currencies, so each amount counts as if it were in {case}. Enter these costs in {case}: "
        f"{names}."
    )


# ── the refusals ─────────────────────────────────────────────────────────────


def _due(due: list[tuple[str, int]]) -> tuple[str, str]:
    names = list(dict.fromkeys(name for name, _y in due))
    return (f"cost{'s' if len(names) > 1 else ''} of {_first([f'“{asset(n)}”' for n in names])}",
            f"in {years(y for _n, y in due)} money")  # fmt: skip


def refuse_no_rate(due, to_year: int) -> str:
    costs, money = _due(due)
    return (
        f"Escalation capex: enter a rate, or 0 for none. The {costs} {_be(costs)} {money}, and the case "
        f"converts {_them(costs)} to its {to_year} money at this rate."
    )


def refuse_real_basis(due, to_year: int) -> str:
    costs, money = _due(due)
    return (
        f"Price basis: choose nominal, or enter the costs in {to_year} money. The {costs} {_be(costs)} "
        f"{money}, and a case in real prices has no rate to convert {_them(costs)}."
    )


def refuse_after_base_year(due, to_year: int, base_year: int) -> str:
    costs, money = _due(due)
    return (
        f"Currency year: enter {base_year} or earlier. {to_year} is after the case's base year, {base_year}, "
        f"so the price rise would count twice for the {costs}, which {_be(costs)} {money}."
    )


def _be(costs: str) -> str:
    return "are" if costs.startswith("costs") else "is"


def _them(costs: str) -> str:
    return "them" if costs.startswith("costs") else "it"
