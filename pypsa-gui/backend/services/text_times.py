# SPDX-License-Identifier: MIT
"""Read uploaded timestamps without guessing the order of numeric dates."""

import re
from collections.abc import Iterable
from datetime import date
from functools import cache

import pandas as pd

_YEAR_LAST = re.compile(
    r"^([0-9]{1,2})\s*([./-])\s*([0-9]{1,2})\s*\2\s*([0-9]{4}|[0-9]{2})(?=$|[Tt\s,])"
)
_YEAR_FIRST = re.compile(r"^[0-9]{4}(?![0-9])")
_MONTH = (
    r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|"
    r"Jul(?:y)?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|"
    r"Dec(?:ember)?)"
)
_MONTH_NAME = re.compile(rf"\b{_MONTH}\b", re.IGNORECASE)
_COMPACT_DATE = re.compile(
    rf"^(?:[0-9]{{8}}|[0-9]{{1,2}}{_MONTH}[0-9]{{4}})(?=$|[Tt\s])",
    re.IGNORECASE,
)
_AMBIGUOUS = (
    "The dates can be read in two ways (day or month first). Write them as 2025-02-01."
)


class TextTimeError(ValueError):
    """An uploaded timestamp or date order could not be read."""


@cache
def _expand_legacy_year(text: str) -> int:
    # Month and day agree here so pandas supplies its usual two-digit-year window.
    # Only two-digit tokens reach this function, so the cache holds at most 100 years.
    return pd.to_datetime(f"01/01/{text}", format="mixed").year


def _calendar_date(year: int, month: int, day: int) -> date | None:
    try:
        return date(year, month, day)
    except ValueError:
        return None


def read_times(values: Iterable[object], *, utc: bool = False) -> pd.DatetimeIndex:
    """Read date order across the whole column, then parse time and offsets.

    Excel date cells and year-first text keep pandas' native parsing. Dots
    always mean day first. Slash and hyphen dates with a trailing year must
    agree on one order before any of their values can be interpreted.
    """
    normalized = list(values)
    candidates = {0, 1}  # (day first, month first) in each row's date pair
    infer = []
    native = year_last = False
    for index, value in enumerate(normalized):
        if not isinstance(value, str):
            native |= isinstance(value, date) and value is not pd.NaT
            continue
        text = value.strip()
        if not text or _YEAR_FIRST.match(text):
            continue
        match = _YEAR_LAST.match(text)
        if not match:
            if not (_MONTH_NAME.search(text) or _COMPACT_DATE.match(text)):
                raise TextTimeError(_AMBIGUOUS)
            continue
        year_last = True
        first, separator, second, year_text = match.groups()
        year = int(year_text) if len(year_text) == 4 else _expand_legacy_year(year_text)
        first, second = int(first), int(second)
        suffix = text[match.end() :]
        if suffix.startswith(","):
            suffix = " " + suffix[1:].lstrip()
        dmy = _calendar_date(year, second, first)
        mdy = _calendar_date(year, first, second) if separator != "." else None
        dates = (dmy, mdy)
        possible = {
            order for order, calendar in enumerate(dates) if calendar is not None
        }
        if not possible:
            spelling = "day-first" if separator == "." else "numeric"
            raise TextTimeError(f"row {index + 2}: invalid {spelling} date")
        candidates &= possible
        if not candidates:
            raise TextTimeError(
                f"row {index + 2}: the day/month order conflicts with earlier rows. "
                "Write the dates as 2025-02-01."
            )
        if separator == ".":
            assert dmy is not None
            normalized[index] = dmy.isoformat() + suffix
        else:
            infer.append((index, dates, suffix))

    if native and year_last:
        raise TextTimeError(
            "The timestamp column mixes workbook dates with day or month first text dates. "
            "Write every date as 2025-02-01."
        )
    if infer:
        if len(candidates) == 2:
            raise TextTimeError(_AMBIGUOUS)
        (order,) = candidates
        for index, dates, suffix in infer:
            chosen = dates[order]
            assert chosen is not None  # the common order was valid in every row
            normalized[index] = chosen.isoformat() + suffix

    try:
        return pd.DatetimeIndex(pd.to_datetime(normalized, utc=utc, format="mixed"))
    except (TypeError, ValueError) as exc:
        raise TextTimeError(str(exc)) from exc
