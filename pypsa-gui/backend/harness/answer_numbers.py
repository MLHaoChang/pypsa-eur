"""How the checked answer's text shows a figure (assistant-assurance 36).

Display only: the facts, blocks and receipts keep the exact checked value, and
the export carries it. The answer text is hashed as built (``content_sha256``),
so a stored answer keeps the text it was saved with.

Only measured quantities pass through here: ids, years, periods, profile
versions and snapshot counts are printed as they are (GK B (81) G2).

- ``quantity``: four significant figures, "," thousands and "." decimals
  whatever the locale, a whole value exact ("1.68", "4.132", "1,234,568").
  A rounded figure never reads as a round number the value is not: 0.99996
  prints "0.99996", not "1", so it is never shown equal to, or on the wrong
  side of, a whole-number limit (GK B G3).
- ``money`` / ``unit_price``: the app's money notation (``utils/money.ts``,
  ruling (ad)): "$ 4.13", "-€ 4.6 m", "€ 43.2/MWh".
- ``percent``: a rate or IRR stored as a fraction, as a percent ("13.07 %").
- A missing or non-finite figure is "not available", never "nan" or "0".
"""

from __future__ import annotations

import math
import re
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal

from services.reports.chapters import MONEY_SYMBOL, fmt_money_short

NOT_AVAILABLE = "not available"
_NBSP = " "
# The IRR units /1 ("fraction/year") and /2, /3 (investment_calculations.IRR_UNIT) store.
IRR_UNITS = frozenset({"fraction/year", "/yr (0.01 = 1 %)"})
# Three capitals read as a currency code (finance accepts any ISO-style code) unless they are a
# physical unit the profiles define; tests walk every live unit.
_CODE = re.compile(r"^[A-Z]{3}$")
_NOT_MONEY = frozenset({"MVA"})


def _currency(code: str) -> bool:
    return bool(_CODE.match(code)) and code not in _NOT_MONEY


_PER = re.compile(r"^([A-Z]{3})/(\S+)$")
_FEWEST, _MOST = 4, 10


def _finite(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _fixed(v: float, digits: int) -> str:
    """``v`` to ``digits`` significant figures, never fewer than its whole part, no exponent."""
    d = Decimal(repr(float(v)))
    q = d.quantize(
        Decimal(1).scaleb(min(0, d.adjusted() - digits + 1)), rounding=ROUND_HALF_UP
    )
    s = f"{q:,f}"
    return s.rstrip("0").rstrip(".") if "." in s else s


def _significant(s: str) -> int:
    """The digits a printed figure states, leading and trailing zeros left out."""
    return len(re.sub(r"\D", "", s).strip("0"))


def quantity(v) -> str:
    if not _finite(v):
        return NOT_AVAILABLE
    if float(v).is_integer():
        return f"{int(v):,}"
    for digits in range(_FEWEST, _MOST + 1):
        s = _fixed(v, digits)
        if _significant(s) >= _FEWEST:
            return s
    # Within ten figures the value is the short one ("1.68" for 1.6800000000000002).
    return _fixed(v, _FEWEST)


def percent(fraction) -> str:
    return quantity(fraction * 100) + " %" if _finite(fraction) else NOT_AVAILABLE


def _sign_first(v: float, unsigned: str) -> str:
    """The minus before the currency symbol, never on a figure that rounds to zero (money.ts)."""
    return "-" + unsigned if v < 0 and re.search(r"[1-9]", unsigned) else unsigned


def money(v, currency: str) -> str:
    return _sign_first(v, fmt_money_short(v, currency)) if _finite(v) else NOT_AVAILABLE


def unit_price(v, currency: str) -> str:
    """money.ts ``unitPrice``: below 1,000 ``money``'s three figures, from 1,000 a whole
    number with separators; never k/m, since "€ 1.2 k/t" misreads. The caller adds "/MWh"."""
    if not _finite(v):
        return NOT_AVAILABLE
    a = abs(v)
    if a < 1e3:
        return _sign_first(v, fmt_money_short(a, currency))
    return _sign_first(v, f"{MONEY_SYMBOL.get(currency, currency)}{_NBSP}{round(a):,}")


def figure(v, unit: str) -> str:
    """A checked fact as the answer text shows it, with its unit."""
    if not _finite(v):
        return NOT_AVAILABLE
    if unit in IRR_UNITS:
        return percent(v)
    if _currency(unit):
        return money(v, unit)
    per = _PER.match(unit)
    if per and _currency(per[1]):
        currency, denominator = per.groups()
        if denominator == "year":
            return money(v, currency) + "/yr"
        return unit_price(v, currency) + "/" + denominator
    return f"{quantity(v)} {unit}"


_MONTHS = (
    "Jan",
    "Feb",
    "Mar",
    "Apr",
    "May",
    "Jun",
    "Jul",
    "Aug",
    "Sep",
    "Oct",
    "Nov",
    "Dec",
)
_STAMP = re.compile(r"^(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2})")


def _valid(m) -> bool:
    try:
        datetime(*(int(m[i]) for i in range(1, 6)))
    except ValueError:
        return False
    return True


def noun(n, singular: str, plural: str | None = None) -> str:
    """A count with its noun in agreement: "1 generator", "0 generators", "2 generators". Display only."""
    return f"{n} {singular if n == 1 else plural or singular + 's'}"


def window(start, end) -> str:
    """The window, naming the investment period(s) when a bound is a multi-period
    label (`<period>|<timestep>`, as a whole-run record keeps its bounds)."""
    (pa, sa), (pb, sb) = (str(v).partition("|")[::2] for v in (start, end))
    if not (pa and pb and "|" in str(start) and "|" in str(end)):
        return _window(start, end)
    if pa != pb:
        return f"period {pa} {sa} to period {pb} {sb}"
    return f"period {pa}, {_window(sa, sb)}"


def _window(start, end) -> str:
    """``utils/readableTime.ts`` ``readableWindow``: "1 Jan 2026, 00:00–01:00", or both dates when
    the window spans days. The snapshot's own wall time; an unparsed stamp ("2030") as recorded."""
    a, b = _STAMP.match(str(start)), _STAMP.match(str(end))
    if not all(m and _valid(m) for m in (a, b)):
        return f"{start} to {end}"

    def day(m):
        return f"{int(m[3])} {_MONTHS[int(m[2]) - 1]} {m[1]}"

    def time(m):
        return f"{m[4]}:{m[5]}"

    return (
        f"{day(a)}, {time(a)}–{time(b)}"
        if day(a) == day(b)
        else f"{day(a)}, {time(a)} – {day(b)}, {time(b)}"
    )
