# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
What a verdict says of assumed failure data and of units without any (ASSUMED-RANGE-1), in the user's words. Written
once here; the study's review, the Guided headline and the reliability check show these sentences as they are.
"""

from __future__ import annotations

from services.adequacy.rare_outages import quoted


def _hours(v: float) -> str:
    if v <= 0.0:
        return "0"
    if v < 0.05:
        return "less than 0.1"
    return f"{v:,.0f}" if v >= 100 else f"{v:.1f}".removesuffix(".0")


def figure(verdict: str | None, said: dict) -> str:
    """The shortfall of the case that decides, or of both when neither does; of a staged plan, in the period the
    verdict comes from."""
    period = said.get("period")
    if said.get("good_period"):
        good, bad = (
            _hours(said[k]["lole_h_per_year"]) for k in ("good_case", "bad_case")
        )
        return (
            f"{good} h a year in {said['good_period']} in the good case, "
            f"{bad} in {period} in the bad case"
        )
    return _cases(verdict, said) + (f", in the {period} period" if period else "")


def stages_note(said: dict) -> str:
    """Which case the hours in the list of a staged plan's periods are for (UX (68))."""
    out = (
        "These hours are for the bad case of the assumed failure data. The ranges in brackets run from the good case "
        "to the bad case."
    )
    if any(u["bad"] is None for u in said["units"]):
        out += " Where there is no bad case, the good case is used."
    return out


def _cases(verdict: str | None, said: dict) -> str:
    good, bad = (_hours(said[k]["lole_h_per_year"]) for k in ("good_case", "bad_case"))
    if said["cause"] == "no_bad_end":
        return f"{good} h a year in the good case"
    if verdict == "pass":
        return f"{bad} h a year in the bad case"
    if verdict == "fail":
        return f"{good} h a year even in the good case"
    return f"{good} h a year in the good case, {bad} in the bad case"


def _enter(names: list[str]) -> str:
    return (
        "Enter its failure rate and repair time"
        if len(names) == 1
        else "Enter their failure rates and repair times"
    )


def verdict_text(verdict: str | None, said: dict, rests: str = "") -> str | None:
    """The verdict and what it rests on; None where the ranges are not what it says something about: without a goal,
    and where a single case is not decided by itself. ``rests``: what a met goal holds under besides
    (``fuel_tank.only_if``)."""
    names = [u["name"] for u in said["units"]]
    if verdict == "pass":
        return (
            f"Reached even in the bad case{rests and f', {rests}'}. This rests on assumed failure data for "
            f"{quoted(names)}."
        )
    if verdict == "fail":
        return "Not reached, even in the good case of the assumed failure data."
    named = [x for group in said["deciding"] for x in group]
    if said["cause"] == "units":
        return (
            f"Not decided. It depends on {quoted(named)}: in the good case the goal is reached, in the bad case it is "
            f"missed. {_enter(named)} to settle it."
        )
    if said["cause"] == "several":
        return (
            f"Not decided. It depends on the assumed failure data of {quoted(names)} together. Enter the failure rates "
            "and repair times you know."
        )
    if said["cause"] == "no_bad_end":
        own = {u["name"] for u in said["units"] if u["class"] == "own"}
        unpublished = [x for x in named if x not in own]
        entered = [x for x in named if x in own]
        parts = []
        if unpublished:
            parts.append(
                f"For {quoted(unpublished)} no failures in operation are published, so there is no bad case. "
                f"{_enter(unpublished)}."
            )
        if entered:
            parts.append(f"For {quoted(entered)} you entered no bad case. Enter one.")
        return " ".join(["Not decided.", *parts])
    if said["cause"] == "not_looked":
        return (
            "Not decided. The app could not tell which machine decides. Enter the failure rates and repair times you "
            "know."
        )
    return None


def notes(verdict: str | None, said: dict, *, shared: bool) -> list[str]:
    """What the simulation leaves out about these units. ``shared``: failures of several units at once are counted."""
    case = "good" if said["cause"] == "no_bad_end" else "bad"
    out = [
        f"Other figures of this study, such as the unserved energy, are those of the {case} case."
    ]
    if verdict is None or said["cause"] == "draws":
        names = quoted(u["name"] for u in said["units"])
        out.append(f"This rests on assumed failure data for {names}.")
    if len(said["units"]) > 1 and not shared:
        out.append(
            "Failures that hit several of the machines with assumed failure data at once are not counted, so the real "
            "shortfall can be higher."
        )
    if verdict == "pass" and not said["every_mix"]:
        out.append(
            "With several different batteries, not every mix of good and bad cases was simulated; in rare cases a mix "
            "can be worse."
        )
    return out


def hold_text(names: list[str]) -> str:
    """Why a goal that would be reached is not decided: these units have no failure data."""
    one = len(names) == 1
    return (
        f"Not decided. The goal is reached if {quoted(names)} never {'fails' if one else 'fail'}, but "
        f"{'it has' if one else 'they have'} no failure data. {_enter(names)}, or choose assumed failure data for "
        f"{'it' if one else 'them'}."
    )


def missing_note(no_data: dict | None) -> str:
    """What a loop that sizes the plan says of its supply without failure data; "" without any."""
    return f" {no_data['text']}" if no_data else ""


def met_condition(status: str, no_data: dict | None) -> str:
    """What a met verdict of a loop that sizes the plan adds when supply without failure data helped to meet it."""
    if status != "met" or not no_data:
        return ""
    names = no_data["names"]
    one = len(names) == 1
    return (
        f" This holds only if {quoted(names)} never {'fails' if one else 'fail'}: {'it has' if one else 'they have'} no "
        "failure data, so a reliability study of this plan stays not decided."
    )


def sizing_note(n, inputs) -> str:
    """The loops sample the bad ends of assumed failure data, and say so; "" without any."""
    from services.adequacy.range_certificate import fleet_ranges

    units, _alike = fleet_ranges(n, inputs)
    if not units:
        return ""
    names = quoted(name for _c, name in units)
    return (
        f" The bad case of the assumed failure data of {names} is used throughout, so the plan can be larger than it "
        "has to be. Where no bad case is published, the good case is used."
        if any(r.bad is None for r, _key in units.values())
        else f" The bad case of the assumed failure data of {names} is used throughout, so the plan can be larger than "
        "it has to be."
    )


def front_note(units: dict[str, bool]) -> str:
    """What the comparison of designs by cost says of its assumed failure data; "" without any. ``units``: each name and
    whether it has a bad end."""
    both = [x for x, has_bad in units.items() if has_bad]
    good = [x for x, has_bad in units.items() if not has_bad]
    start = "Every design is shown for the"
    if both and good:
        have = "which has" if len(good) == 1 else "which have"
        return (
            f"{start} bad case of the assumed failure data of {quoted(both)}, and for the good case of {quoted(good)}, "
            f"{have} no bad case. The real shortfall can be lower or higher."
        )
    if both:
        return f"{start} bad case of the assumed failure data of {quoted(both)}, so the real shortfall can be lower."
    if good:
        return (
            f"{start} good case of the assumed failure data of {quoted(good)}, because there is no bad case. The real "
            "shortfall can be higher."
        )
    return ""


def front_note_without_data(names: list[str]) -> str:
    """What the comparison of designs by cost says of the supply without failure data in any of the designs."""
    return (
        f"Every design counts {quoted(names)} as never failing, because {'it has' if len(names) == 1 else 'they have'} "
        "no failure data. The real shortfall can be higher."
    )


def without_data(n, *, buses=None, storage=()) -> dict | None:
    """``{names, text}`` of the supply without failure data, counted as never failing; None without any. ``buses``
    limits the generators to one side; ``storage`` are the simulated stores. An import Link without data is not named: the
    engines count it as 0 MW, which its own note says."""
    from services.adequacy.copt import must_take_generators
    from services.adequacy.eh_readiness import _NOT_EQUIPMENT_KW
    from services.adequacy.occurrence import FLAG_COL, flag_is_set

    gens = n.generators
    names = []
    for g in must_take_generators(n):
        carrier = str(gens.at[g, "carrier"]).lower()
        if buses is not None and str(gens.at[g, "bus"]) not in buses:
            continue
        if any(k in carrier for k in _NOT_EQUIPMENT_KW):
            continue
        if FLAG_COL in gens.columns and flag_is_set(gens.at[g, FLAG_COL]):
            continue
        names.append(g)
    names += [str(s.name) for s in storage if s.source == "missing" and s.p_nom_mw > 0]
    if not names:
        return None
    one = len(names) == 1
    return {
        "names": names,
        "text": f"{quoted(names)} {'has' if one else 'have'} no failure data and {'is' if one else 'are'} counted as "
        "never failing, so the real shortfall can be higher.",
    }
