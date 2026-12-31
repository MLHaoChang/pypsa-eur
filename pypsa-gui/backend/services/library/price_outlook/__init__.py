"""The price outlook: one path a year for gas, CO2 and power, joined from three publishers.

Each publisher's values stand once, in its own file beside this one, as published (unit, money
year, label, licence). ``rule.json`` holds what this library adds: the money year of the path, the
conversions, the assumptions and which publisher counts in which years. ``joined`` reads them and
gives the path in EUR of that money year. Nothing reads the path yet; it changes no result.

A year's ``kind`` says what the value is: ``futures`` and ``projection`` are a publisher's value
converted; ``joined line`` (a straight line between two publishers) and ``own middle`` (the middle
of two publishers) are assumptions of this library and are named so wherever a figure is shown.
A year without a value is absent from the path, never zero.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from functools import cache
from pathlib import Path

_HERE = Path(__file__).parent
SOURCES = {
    "ecb": "ecb-2026-12.json",
    "dea": "dea-af26.json",
    "tyndp": "tyndp-2026.json",
}
SERIES = ("gas", "co2", "power")
UNITS = {"gas": "EUR/MWh", "co2": "EUR/t CO2", "power": "EUR/MWh"}
_MWH_PER_GJ = 3.6


class PriceOutlookError(ValueError):
    """A file of the outlook is missing a value the rule asks for."""


@dataclass(frozen=True)
class YearPrice:
    year: int
    value: float
    kind: str  # "futures" | "projection" | "joined line" | "own middle"
    sources: tuple[str, ...]
    assumptions: tuple[str, ...]
    low: float | None = None
    high: float | None = None


@cache
def _file(name: str) -> dict:
    try:
        return json.loads((_HERE / name).read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise PriceOutlookError(
            f"the price outlook file {name} is not installed"
        ) from None


def rule() -> dict:
    return _file("rule.json")


def source(key: str) -> dict:
    return _file(SOURCES[key])


def _factor_to_money_year(from_year: int) -> float:
    """What a price of ``from_year`` money is multiplied by to be in the rule's money year."""
    target, rates = rule()["money_year"], source("ecb")["hicp_percent"]["values"]
    lo, hi = sorted((from_year, target))
    try:
        between = [1 + rates[str(y)] / 100 for y in range(lo + 1, hi + 1)]
    except KeyError as exc:
        raise PriceOutlookError(f"no inflation for {exc.args[0]}") from None
    f = 1.0
    for b in between:
        f *= b
    return f if from_year < target else 1 / f


def _published(key: str, series: str) -> dict[int, float]:
    """One publisher's series in the path's unit and money year, without this library's additions."""
    src = source(key)
    s = src["series"][series]
    per_unit = {"EUR/MWh": 1.0, "EUR/t CO2": 1.0, "EUR/GJ": _MWH_PER_GJ}
    out = {}
    for y, v in s["values"].items():
        year = int(y)
        if s["unit"].startswith("DKK"):
            v = (
                v
                / rule()["dkk_per_eur"]["value"]
                * (_MWH_PER_GJ if s["unit"] == "DKK/GJ" else 1.0)
            )
        else:
            v = v * per_unit[s["unit"]]
        money = (
            year
            if src["money"].startswith("nominal")
            else int(src["money"].rsplit(" ", 1)[1])
        )
        out[year] = v * _factor_to_money_year(money)
    return out


def _on_line(points: dict[int, float], year: int) -> float | None:
    if year in points:
        return points[year]
    before = [y for y in points if y < year]
    after = [y for y in points if y > year]
    if not before or not after:
        return None
    a, b = max(before), min(after)
    return points[a] + (points[b] - points[a]) * (year - a) / (b - a)


def _gas(key: str) -> tuple[dict[int, float], tuple[str, ...]]:
    g = rule()["gas"]
    values = _published(key, "gas")
    if key == "ecb":
        f = g["upper_to_lower_heating_value"]["value"]
        add = g["delivery"]["to_2029"]
        return {y: v * f + add for y, v in values.items()}, (
            "heating value",
            "delivery",
        )
    if key == "tyndp":
        add = g["delivery"]["from_2035"]
        return {y: v + add for y, v in values.items()}, ("delivery",)
    return values, ()


def _take(series: str, key: str) -> tuple[dict[int, float], tuple[str, ...]]:
    return _gas(key) if series == "gas" else (_published(key, series), ())


def joined(series: str) -> list[YearPrice]:
    """The path of one price, a value for each year the rule names, in EUR of the rule's money year."""
    if series not in SERIES:
        raise PriceOutlookError(f"unknown price “{series}”; known: {', '.join(SERIES)}")
    spans = rule()[series]["years"]
    out: list[YearPrice] = []
    for span in spans:
        take = span["take"]
        for year in range(span["from"], span["to"] + 1):
            if take in SOURCES:
                values, assumed = _take(series, take)
                v = _on_line(values, year)
                if v is None:
                    raise PriceOutlookError(
                        f"{SOURCES[take]} has no {series} value for {year}"
                    )
                on_line = year not in values
                out.append(
                    YearPrice(
                        year,
                        v,
                        "joined line" if on_line else source(take)["kind"],
                        (take,),
                        assumed
                        + (("line between the publisher's years",) if on_line else ()),
                    )
                )
            elif take == "middle":
                a, b = (_on_line(_take(series, k)[0], year) for k in ("dea", "tyndp"))
                if a is None or b is None:
                    raise PriceOutlookError(
                        f"no two values for the middle of {series} in {year}"
                    )
                out.append(
                    YearPrice(
                        year,
                        (a + b) / 2,
                        "own middle",
                        ("dea", "tyndp"),
                        ("middle of two publishers",),
                        min(a, b),
                        max(a, b),
                    )
                )
            elif take == "line":
                out.append(
                    YearPrice(
                        year,
                        float("nan"),
                        "joined line",
                        (),
                        ("line between two publishers",),
                    )
                )
            else:
                raise PriceOutlookError(f"unknown rule “{take}” for {series}")
    known = {p.year: p.value for p in out if p.value == p.value}
    filled = []
    for p in out:
        if p.value != p.value:
            v = _on_line(known, p.year)
            if v is None:
                raise PriceOutlookError(
                    f"the line of {series} in {p.year} has no value on one side"
                )
            ends = tuple(
                q.sources[0]
                for q in out
                if q.year
                in (
                    max(y for y in known if y < p.year),
                    min(y for y in known if y > p.year),
                )
            )
            p = YearPrice(p.year, v, p.kind, ends, p.assumptions)
        filled.append(p)
    return filled
