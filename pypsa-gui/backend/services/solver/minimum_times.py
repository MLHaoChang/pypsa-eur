"""The longest minimum up or down time of an on/off unit: a year. No unit has to run or stand for longer."""

from __future__ import annotations

import functools

import pandas as pd
from pypsa.optimization import optimize

MOST = 8760
FIELDS = {"min_up_time": "minimum up time", "min_down_time": "minimum down time"}


class MinimumTime(ValueError):
    """A minimum time that nothing may calculate with."""


def sentence(field: str, unit, value: float) -> str:
    """What is wrong with ``value`` hours, and what to enter."""
    name = str(unit)[:80].encode(errors="replace").decode()
    if pd.isna(value):
        return f"The {FIELDS[field]} of “{name}” is not a number of hours. Enter at most {MOST:,}."
    stated = f" ({value:,.0f} h)" if value < 1e9 else ""
    return f"The {FIELDS[field]} of “{name}”{stated} is longer than {MOST:,} hours, a year. Enter at most {MOST:,}."


def snapshots(df: pd.DataFrame, unit, field: str) -> int:
    """The minimum time of one unit; one that is longer than a year or no number is refused."""
    held = df.at[unit, field]
    value = pd.to_numeric(0 if held is None else held, errors="coerce")
    if pd.isna(value) or value > MOST:
        raise MinimumTime(sentence(field, unit, value))
    return int(value)


def too_long(c) -> list[tuple[str, str]]:
    """``(unit, sentence)`` for each on/off unit of the component ``c`` with a longer one."""
    df = c.static
    if df.empty or "committable" not in df:
        return []
    on_off = df[df["committable"].fillna(False).astype(bool)]
    found = []
    for field in FIELDS:
        if field not in on_off:
            continue
        hours = pd.to_numeric(on_off[field], errors="coerce")
        for unit, value in hours[hours > MOST].items():
            found.append((str(unit), sentence(field, unit, value)))
    return found


def install() -> None:
    """Once per process, for every solve of it: also for those that nothing checks before."""
    plain = optimize.define_operational_constraints_for_committables
    if getattr(plain, "minimum_times", False):
        return

    @functools.wraps(plain)
    def define_operational_constraints_for_committables(n, sns, component):
        for _, sentence in too_long(n.c[component]):
            raise ValueError(sentence)
        return plain(n, sns, component)

    define_operational_constraints_for_committables.minimum_times = True
    optimize.define_operational_constraints_for_committables = (
        define_operational_constraints_for_committables
    )
