# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""The sentences about costs recorded in another money year or currency than the case's (MONEY-YEAR-2, -3),
one each: the page, the workbook, the printed report, the refusals and the assistant all read them here."""

from __future__ import annotations

import math
import re
from collections.abc import Iterable
from decimal import Decimal

from services.finance.irr_note import is_writable

#: Names a sentence lists before it says "and N more" (the files list them all).
MAX_NAMES = 5

#: What a project file may hold: the years as the case's own (`FinanceInputs.currency_year`), a name as long as the
#: app allows one, and more rows than a network has costs.
YEARS = (1900, 2200)
MAX_CURRENCY = 8
MAX_NAME = 256
MAX_ROWS = 2000
MAX_RATE = 10**12
_CONTROL = re.compile(r"[\x00-\x1f\x7f\ufffe\uffff]")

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

#: The other reasons, and the value their sentence names.
_KEPT_NEEDS = {"other_currency": "currency", "variable_cost": "money_year"}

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
    """A rate as "2.5 %", its digits written out ("100,000,000 %", never "1e+08 %")."""
    v = r * 100
    if v > MAX_RATE:
        return f"more than {MAX_RATE:,} %"
    return f"{Decimal(f'{v:g}'):,f} %"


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


# ── what a project file holds ────────────────────────────────────────────────


def year(v) -> int | None:
    """A whole year in `YEARS`, else None."""
    whole = isinstance(v, int) and not isinstance(v, bool)
    return v if whole and YEARS[0] <= v <= YEARS[1] else None


def short(v, limit: int) -> str | None:
    """A text that every answer and file can carry and is no longer than `limit`, else None."""
    ok = isinstance(v, str) and len(v) <= limit and is_writable(v)
    return v if ok and not _CONTROL.search(v) else None


def _name(v) -> str | None:
    return short(v[:MAX_NAME], MAX_NAME) if isinstance(v, str) else None


def _amount(v) -> float | None:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    try:
        return float(v) if math.isfinite(v) else None
    except OverflowError:
        return None


def stored_block(payload) -> dict | None:
    """The `money_conversion` block of a report's project payload, None without one. Every reader of a stored block
    goes through this one: a report can come from a file, so a row, a rate or a year that cannot be read is
    left out, names are cut, and the sentences are written anew from what is left."""
    block = payload.get("money_conversion") if isinstance(payload, dict) else None
    currency = (
        short(block.get("currency"), MAX_CURRENCY) if isinstance(block, dict) else None
    )
    if currency is None:
        return None
    to, r = year(block.get("to_year")), _amount(block.get("rate"))

    def read(key: str, more) -> list[dict]:
        rows = block.get(key)
        out = []
        for x in rows[:MAX_ROWS] if isinstance(rows, list) else ():
            if not isinstance(x, dict):
                continue
            row = {
                "asset": _name(x.get("asset")), "item": _name(x.get("item")), "period": _name(x.get("period")),
                "amount": _amount(x.get("amount")), "currency": short(x.get("currency"), MAX_CURRENCY),
                "money_year": year(x.get("money_year")),
            }  # fmt: skip
            if None in (row["asset"], row["item"], row["amount"]):
                continue
            row["item_text"] = item(row)
            if (rest := more(x, row)) is not None:
                out.append({**row, **rest})
        return out

    def new(x, row):
        v = _amount(x.get("converted"))
        if None in (v, row["currency"], row["money_year"]):
            return None
        return {
            "converted": v,
            "year_from_investment": x.get("year_from_investment") is True,
        }

    def as_recorded(x, row):
        reason = short(x.get("reason"), MAX_NAME)
        needs = _KEPT_NEEDS.get(reason, None if reason in _KEPT else "reason")
        if needs is not None and row.get(needs) is None:
            return None
        price, per = _amount(x.get("price")), _name(x.get("price_per"))
        if price is None or per is None:
            price = per = None
        rest = {"reason": reason, "price": price, "price_per": per}
        return {**rest, "text": kept({**row, **rest}, to)}

    converted = read("converted", new) if to is not None and r is not None else []
    out = {
        "to_year": to, "currency": currency, "rate": r if converted else None, "assumed": bool(converted),
        "sized_as_recorded": block.get("sized_as_recorded") is True, "converted": converted,
        "kept": read("kept", as_recorded),
    }  # fmt: skip
    if not converted and not out["kept"]:
        return None
    return with_sentences(out)


def with_sentences(block: dict) -> dict:
    """The block with its title, its lead (`lead_default_rate`: the page's, when a template's untouched
    escalation is the rate) and its warning."""
    return {**block, "title": title(block), "lead": lead(block),
            "lead_default_rate": lead(block, default_rate=True), "warning": other_currency(block)}  # fmt: skip


def check_stored(report) -> None:
    """The block of a report that a project file holds, in place, as `stored_block` reads it."""
    at = report
    for key in ("sections", "project", "payload"):
        at = at.get(key) if isinstance(at, dict) else None
    if isinstance(at, dict) and "money_conversion" in at:
        if (block := stored_block(at)) is None:
            del at["money_conversion"]
        else:
            at["money_conversion"] = block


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


def refuse_rate_too_low(cls: str) -> str:
    return (
        f"Escalation {cls}: enter a rate above -100 %. At -100 % a year or less, prices fall to nothing or "
        "below, so the case has no usable amounts."
    )


def refuse_rate_too_high(money_year: int, to_year: int, r: float) -> str:
    return (
        f"Escalation capex: enter a lower rate. At {rate(r)} a year, costs in {money_year} money have no "
        f"usable amount in the case's {to_year} money."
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
