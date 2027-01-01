# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
What a verdict says of assumed failure data and of units without any (ASSUMED-RANGE-1), in the user's words. Written
once here; the study's review, the Guided headline and the reliability check show these sentences as they are.
"""

from __future__ import annotations

from services.adequacy.assumed_ranges import CLASSES
from services.adequacy.lole_verdict import FAULT_NEXT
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
    out = f"These hours are for {_shown_case(said, 'bad')}. The ranges in brackets run from the good case to the bad case."
    if any(u["bad"] is None for u in said["units"]):
        out += " Where there is no bad case, the good case is used."
    return out


def _cases(verdict: str | None, said: dict) -> str:
    good, bad = (_hours(said[k]["lole_h_per_year"]) for k in ("good_case", "bad_case"))
    if average := said.get("average_case"):
        ends = "" if said["cause"] == "no_bad_end" else f", {bad} in the bad case"
        return f"{_hours(average['lole_h_per_year'])} h a year ({good} in the good case{ends})"
    if said["cause"] == "no_bad_end":
        return f"{good} h a year in the good case"
    if verdict == "pass":
        return f"{bad} h a year in the bad case"
    if verdict == "fail":
        return f"{good} h a year even in the good case"
    return f"{good} h a year in the good case, {bad} in the bad case"


def _shown_case(said: dict, case: str) -> str:
    """Whose hours a result shows: one case of the assumed failure data, the average of a plant's joint failures."""
    data = f"the {case} case of the assumed failure data"
    if not said.get("average_case"):
        return data
    average = (
        "the average of the figures for failures of several units at the same time"
    )
    return f"{data} and {average}" if said["units"] else average


def _enter(names: list[str]) -> str:
    return (
        "Enter its failure rate and repair time"
        if len(names) == 1
        else "Enter their failure rates and repair times"
    )


def together(names: list[str]) -> str:
    """What is assumed of a plant's units beyond each one's own failures (E4-56)."""
    return f"how often several units of {quoted(names)} fail at the same time"


def _basis(said: dict) -> str:
    """What the verdict rests on, as the object of a sentence."""
    names = [u["name"] for u in said["units"]]
    plants = [p["name"] for p in said.get("plants") or ()]
    parts = [f"assumed failure data for {quoted(names)}"] if names else []
    parts += [f"an assumption on {together(plants)}"] if plants else []
    return " and ".join(parts)


def _settles(said: dict) -> str:
    """Whether the named machines' own data can settle a goal; a record between the two cases may still miss it."""
    if said.get("deciding_plants"):
        return "That alone may not settle it."  # nobody can enter how often units fail together
    if said["settles"]:
        return "That can settle it."
    others = said["matter_too"]
    plants = said.get("matter_too_plants") or []
    if not others and not plants:
        return "That alone may not settle it."
    too = [quoted(others)] if others else []
    too += [together(plants)] if plants else []
    one = len(others) + bool(plants) == 1
    return f"That alone doesn't settle it: {' and '.join(too)} {'matters' if one else 'matter'} too."


def verdict_text(verdict: str | None, said: dict) -> str | None:
    """The verdict and what it rests on; None where the ranges are not what it says something about: without a goal,
    and where a single case is not decided by itself."""
    names = [u["name"] for u in said["units"]]
    plants = [p["name"] for p in said.get("plants") or ()]
    if verdict == "pass":
        return f"Reliability goal reached even in the bad case. This rests on {_basis(said)}."
    if verdict == "fail":
        of = " of the assumed failure data" if names else ""
        order = said.get("store_order")
        return f"Reliability goal not reached, even in the good case{of}." + (
            f" This is {order}." if order else ""
        )
    named = [x for group in said["deciding"] for x in group]
    if said["cause"] == "units":
        joint = said.get("deciding_plants") or []
        on = [quoted(named)] if named else []
        on += [together(joint)] if joint else []
        settle = f"{_enter(named)}. {_settles(said)}" if named else _SPARE
        how = (
            "some cases reach the goal and others miss it"
            if said.get("crossed")
            else "in the good case the goal is reached, in the bad case it is not reached"
        )
        return f"Reliability goal not decided. It depends on {' and on '.join(on)}: {how}. {settle}"
    if said["cause"] == "several" and not names:
        return (
            f"Reliability goal not decided. It depends on {together(plants)}. {_SPARE}"
        )
    if said["cause"] == "several":
        return (
            f"Reliability goal not decided. It depends on the assumed failure data of {quoted(names)} together. Enter the failure rates "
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
        return " ".join(["Reliability goal not decided.", *parts])
    if said["cause"] == "fault":
        return (
            "Reliability goal not decided. The bad case of the assumed failure data came out better than the good case. That is a fault "
            f"in the simulation. {FAULT_NEXT}"
        )
    if said["cause"] == "not_looked" and not names:
        return (
            f"Reliability goal not decided. It depends on {together(plants)}. {_SPARE}"
        )
    if said["cause"] == "not_looked":
        return (
            "Reliability goal not decided. The app could not tell which machine decides. Enter the failure rates and repair times you "
            "know."
        )
    return None


def notes(verdict: str | None, said: dict, *, shared: bool) -> list[str]:
    """What the simulation leaves out about these units. ``shared``: failures of several units at once are counted."""
    case = "good" if said["cause"] == "no_bad_end" else "bad"
    out = [
        f"Other figures of this study, such as the unserved energy, are for {_shown_case(said, case)}."
        if said.get("average_case")
        else f"Other figures of this study, such as the unserved energy, are those of the {case} case."
    ]
    if feeders := said.get("feeders"):
        cut, all_of_it = feeders["h_per_year"], feeders["of_h_per_year"]
        if cut >= 0.5 * all_of_it:
            names = feeders["names"]
            # A staged plan shows one period's hours, and these are the whole plan's: no figures beside them.
            staged = said.get("period") or said.get("good_period")
            how_much = (
                f"Over all periods together, most of the hours short in the good case come from outages of {quoted(names)} "
                "alone. "
                if staged
                else f"Of the {all_of_it:.3g} h a year in the good case, {cut:.3g} h come from outages of {quoted(names)} "
                "alone. "
            )
            out.insert(
                0,
                f"{how_much}{'Its' if len(names) == 1 else 'Their'} failure data counts too, beside what the study can't "
                "show for certain.",
            )
    if verdict is None or said["cause"] == "draws":
        out.append(f"This rests on {_basis(said)}.")
    if len(said["units"]) > 1 and not shared:
        out.append(
            "Failures that hit several of the machines with assumed failure data at once are not counted, so the real "
            "shortfall can be higher."
        )
    out += _park_notes(said["units"])
    if verdict == "pass" and not said["every_mix"]:
        out.append(
            "With several different batteries, not every mix of good and bad cases was simulated; in rare cases a mix "
            "can be worse."
        )
    if plants := said.get("plants"):
        out.append(plant_note(plants))
    return out


def _park_notes(units: list[dict]) -> list[str]:
    """What the simulation makes of wind farms and solar parks (GK A2)."""
    parks = [u for u in units if getattr(CLASSES.get(u["class"]), "machine_mw", None)]
    out = []
    if parks:
        out.append(
            "The park's transformer and cable are not counted."
            if len(parks) == 1
            else "The transformers and cables of the parks are not counted."
        )
    if any(u.get("machines", 1) > 1 for u in parks):
        out.append(
            "A standstill of the whole park at once is not simulated, so the shortfall can last longer than shown."
            if len(parks) == 1
            else "A standstill of a whole park at once is not simulated, so the shortfall can last longer than shown."
        )
    return out


#: How to settle a verdict that turns on joint failures: nobody can type in how often they happen.
_SPARE = "Plan spare supply on the site to settle it."


def plant_note(plants: list[dict]) -> str:
    """Where the figures for joint failures come from, and what they leave out."""
    from services.adequacy.joint_ends import SURVEYED

    out = (
        f"The figures for {together([p['name'] for p in plants])} come from a survey of emergency diesel engines in "
        "nuclear plants (Idaho National Laboratory, 2020). For other machines they are borrowed."
    )
    if any(p["units"] > SURVEYED for p in plants):
        out += f" The survey ends at {SURVEYED} units: a failure of all {SURVEYED} counts as one of the whole plant."
    return (
        out
        + " Units in different rows of the network are counted as failing independently."
    )


def hold_text(names: list[str]) -> str:
    """Why a goal that would be reached is not decided: these units have no failure data."""
    one = len(names) == 1
    return (
        f"Reliability goal not decided. The goal is reached if {quoted(names)} never {'fails' if one else 'fail'}, but "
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


def sizing_note(n, frozen) -> str:
    """The loops sample the bad ends of assumed failure data, and say so; "" without any."""
    from services.adequacy.joint_ends import sides
    from services.adequacy.range_certificate import site_ranges

    units, _alike = site_ranges(n, frozen)
    plants = [
        str(u.name).removeprefix("link:")
        for side in sides(frozen)
        for u in side.units
        if u.joint
    ]
    joint = (
        f" For {together(plants)}, the bad case is used throughout." if plants else ""
    )
    if not units:
        return joint
    names = quoted(name for _c, name in units)
    said = (
        f" The bad case of the assumed failure data of {names} is used throughout, so the plan can be larger than it "
        "has to be."
    )
    if any(r.bad is None for r, _key in units.values()):
        said += " Where no bad case is published, the good case is used."
    return said + joint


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


def _on_gas(n, fleets) -> list[str]:
    """The simulated units of ``fleets`` that burn gas."""
    from services.adequacy.bop import fuel_kind

    out = []
    for u in (u for fleet in fleets for u in fleet.units if u.capacity_mw > 0):
        name = str(u.name).removeprefix("link:")
        if name == str(u.name):
            carrier = n.generators.at[name, "carrier"]
        else:
            carrier = n.buses["carrier"].get(n.links.at[name, "bus0"])
        if fuel_kind(carrier) == "gas_supply_line":
            out.append(name)
    return out


def not_counted(
    n, *, storage=(), buses=None, gas_counted=(), cfg=None, grids=()
) -> list[str]:
    """What the hours without electricity leave out at any site, whatever the verdict: a failure of the gas supply, and
    the output of process machines and the failures of a battery as a whole. ``storage`` are the simulated stores; ``buses`` limits the machines
    to one side; ``gas_counted`` are the units whose shared gas supply the simulation does let fail; ``cfg`` holds the
    demand growth; ``grids`` are the simulated fleets behind the grid connection, whose gas comes over other lines."""
    from services.adequacy.activity import active_mask, period_blocks
    from services.adequacy.bop import fuel_kind
    from services.adequacy.copt import _membership_walk, solved_capacity
    from services.adequacy.demand import demand_frame_for, loads_in_service
    from services.adequacy.metrics import electrical_buses, electrical_columns
    from services.adequacy.start_failures import without_a_start
    from services.solver.assumptions import _canonical_load_carrier_key
    from services.solver.process_uc import process_mask

    electric = set(electrical_buses(n, n.buses.index))
    side = electric if buses is None else electric & {str(b) for b in buses}
    gens, links = n.generators, n.links
    gas = [
        g
        for g, *_ in _membership_walk(n, electric)
        if str(gens.at[g, "bus"]) in side
        and fuel_kind(gens.at[g, "carrier"]) == "gas_supply_line"
    ]
    stages = [p for p, *_ in period_blocks(n.snapshots)]
    on = {x for p in stages for x in links.index[active_mask(n, "links", p)]}
    built = [x for x, row in links.iterrows() if x in on and solved_capacity(row) > 0]
    ports = [c for c in links.columns if c.startswith("bus") and c[3:].isdigit()]
    process = process_mask(links)
    makers = []
    for name in built:
        at = {
            c: str(links.at[name, c])
            for c in ports
            if str(links.at[name, c]) in n.buses.index
        }
        if not side.intersection(at.values()):
            continue
        carriers = {c: n.buses.at[b, "carrier"] for c, b in at.items()}
        if (
            at.get("bus1") in side
            and fuel_kind(carriers.get("bus0")) == "gas_supply_line"
        ):
            gas.append(name)
        elif process[name] or (
            at.get("bus0") in side
            and _canonical_load_carrier_key(carriers.get("bus1")) == "hydrogen"
        ):
            makers.append(name)
    gas = [x for x in gas if x not in gas_counted]
    out = []
    if gas:
        out.append(
            f"A failure of the gas supply line is not counted. It would stop {quoted(gas)}"
            f"{' at once' if len(gas) > 1 else ''}, so the real shortfall can be higher."
        )
    behind = [x for x in _on_gas(n, grids) if x not in gas_counted]
    if behind:
        out.append(
            "A failure of the gas supply behind the grid connection is not counted. It would stop "
            f"{quoted(behind)}{' at once' if len(behind) > 1 else ''}, so the real shortfall can be higher."
        )
    stores = [*storage, *(s for grid in grids for s in grid.storage)]
    batteries = [str(s.name) for s in stores if s.q > 0 and s.p_nom_mw > 0]
    if batteries:
        one = len(batteries) == 1
        out.append(
            f"The failures of {quoted(batteries)} are counted on average only: a part of {'its' if one else 'their'} power "
            f"and energy is always taken off, but {'it never stops' if one else 'none of them ever stops'} altogether. The "
            "real shortfall can therefore be higher."
        )
    idle = without_a_start(
        n, [str(g) for g in gens.index if str(gens.at[g, "bus"]) in side]
    )
    if idle:
        out.append(
            f"The chance to fail at a start entered on {quoted(idle)} is not counted: solar and wind have nothing to start."
        )
    if makers:
        loads = [
            x
            for x in electrical_columns(n, list(loads_in_service(n)))
            if str(n.loads.at[x, "bus"]) in side
        ]
        served = n.get_switchable_as_dense("Load", "p_set")[loads]
        scaled = demand_frame_for(n, cfg, demand_scaled_in_place=False)
        for x in scaled.columns.intersection(served.columns):
            served[x] = scaled[x]
        peak = float(served.sum(axis=1).max()) if loads else 0.0
        out.append(
            f"The hours without electricity cover only the site's fixed electricity demand, at most {peak:,.4g} MW. "
            f"Lost production of {quoted(makers)} is not counted."
        )
    return out
