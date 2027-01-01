# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
How many switchgear bays a campus bus needs: the one count that the
investment, the joint optimisation and the equipment schedule use.

A **feeder** is one connection at a bus: a transformer, a cable (all its
parallel runs), a unit, a compensation entry, and at the PCC the grid
connection. Each feeder has one bay. A feeder whose design current is above
the bay's rated current (``i_rated_ka`` of the library's switchgear) has as
many bays in parallel as carry it; they share it only when each has its own
cable. The design current is

- for a transformer, a cable and the grid connection the largest load-flow
  current over every hour and case of the study, N-1 included, summed over a
  cable's runs, with the design margin;
- for a load the larger of that and its peak, both with the margin: a demand
  may grow;
- for a unit with a nameplate, a STATCOM and a shunt reactor the larger of its
  load-flow and its rated current, both without the margin: it cannot deliver
  more for long;
- for a capacitor bank ``CAPACITOR_OVERCURRENT`` times its rated current, or
  its load-flow current if that is larger: its current rises with the voltage
  and with harmonics, and nothing limits it.

The peak and the rating count (``rated_currents``) because a load or a unit
can take more than it does in any hour that was solved. The investment and the
schedule both take the load-flow currents from every hour of the run.

The rated current is at nominal voltage. At the lowest voltage the grid code
allows it is higher; the note says so, and it asks for no extra bay.

A switch at a bus is no feeder here: its bays are not counted, and the ratings
say so (``campus_study.SWITCH_BAYS``). The investment refuses switches.

Where the library gives no rated current, or a load flow has no solution, the
row says "bay current not checked": that is no pass.
"""

import dataclasses
import enum
import math

import pandas as pd

from gridspine.schema.contracts import ContractError
from gridspine.static.branch_years import in_service
from gridspine.static.contingency import V_MIN_PU
from gridspine.templates.campus_assets import value
from gridspine.templates.grid_codes import band_for


class _Grid(enum.Enum):
    """The grid connection's feeder. No name in a campus file equals it, so a unit named so keeps its own bay."""

    FEEDER = "grid connection"

    def __str__(self) -> str:
        return self.value


#: The feeder of the grid operator's connection at the PCC.
GRID_FEEDER = _Grid.FEEDER
#: Names the reason lists before it says how many more there are.
MOST_NAMES = 5
#: The current of a capacitor bank at the breaker, in rated currents: 1.3 for the overload it may carry for good
#: (voltage and harmonics) times 1.1 for a capacitance above its rating. Assumed (GK GridSpine): the text of
#: IEC 60871-1 was not read. The 1.43 is in electrical-engineering-portal.com, "Special measures for switching MV
#: capacitor banks and filter circuits".
CAPACITOR_OVERCURRENT = 1.43
FEEDER_COLUMNS = ["bus", "feeder", "i_ka"]
NOT_CHECKED = "bay current not checked"
_AT_BUS = ("sgen", "load", "shunt", "ext_grid")


def feeder_currents(net) -> pd.DataFrame:
    """The current of every feeder of the solved ``net`` (``FEEDER_COLUMNS``), a cable's runs summed."""
    bus = net.bus["name"].astype(str)
    out = []
    for table, sides in (
        ("trafo", (("hv_bus", "i_hv_ka"), ("lv_bus", "i_lv_ka"))),
        ("line", (("from_bus", "i_from_ka"), ("to_bus", "i_to_ka"))),
    ):
        t, res = net[table], net[f"res_{table}"]
        for at, i_ka in sides:
            out += zip(t[at].map(bus), t["name"].astype(str), res[i_ka])
    for table in _AT_BUS:
        t, res = net[table], net[f"res_{table}"]
        s_mva = (res["p_mw"] ** 2 + res["q_mvar"] ** 2) ** 0.5
        kv = t["bus"].map(net.bus["vn_kv"]) * t["bus"].map(net.res_bus["vm_pu"])
        names = [GRID_FEEDER] * len(t) if table == "ext_grid" else t["name"].astype(str)
        out += zip(t["bus"].map(bus), names, s_mva / (math.sqrt(3) * kv))
    return pd.DataFrame(out, columns=FEEDER_COLUMNS).fillna({"i_ka": 0.0})


def worst_currents(flows: dict) -> dict:
    """``{(bus, feeder): kA}``: the largest current over ``{hour: {case: HourFlow}}``."""
    frames = [
        f.feeders for cases in flows.values() for f in cases.values() if len(f.feeders)
    ]
    if not frames:
        return {}
    return (
        pd.concat(frames, ignore_index=True)
        .groupby(["bus", "feeder"], sort=False)["i_ka"]
        .max()
        .to_dict()
    )


def currents_table(currents: dict) -> pd.DataFrame:
    """``worst_currents`` as the run keeps it: ``grid`` marks the grid connection's own feeder."""
    rows = [
        (bus, str(f), i_ka, f is GRID_FEEDER) for (bus, f), i_ka in currents.items()
    ]
    return pd.DataFrame(rows, columns=[*FEEDER_COLUMNS, "grid"])


def read_currents(path) -> dict:
    """
    ``currents_table`` of a run, back as ``{(bus, feeder): kA}``. A run from before the ``grid`` column names the
    grid connection's feeder in ``feeder``.
    """
    t = pd.read_csv(path, dtype={"bus": str, "feeder": str}, keep_default_na=False)
    grid = (
        t["grid"].astype(str) == "True"
        if "grid" in t
        else t["feeder"] == str(GRID_FEEDER)
    )
    return {
        (bus, GRID_FEEDER if g else f): float(i_ka)
        for bus, f, i_ka, g in zip(t["bus"], t["feeder"], t["i_ka"], grid)
    }


def never_standing(branch_years: dict, periods) -> frozenset:
    """The transformers and cables whose years of service (``static/branch_years``) lie outside every one of ``periods``."""
    return frozenset(
        str(b)
        for b, years in branch_years.items()
        if years is not None and not any(in_service(years, p) for p in periods)
    )


def feeders(
    campus: dict, bus: str, built, grid_side: bool = True, absent=frozenset()
) -> list:
    """
    The feeders at ``bus`` of a campus file's ``campus``; of the units only
    those in ``built`` (``campus_invest.ever_built``). ``grid_side`` False
    leaves out the grid connection's bay, which the grid operator then buys.
    The transformers and cables in ``absent`` stand in no period of the study
    (``never_standing``) and get no bay, like a unit that is never built.
    """
    trafos, cables = campus.get("transformers") or {}, campus.get("cables") or {}
    out = [
        str(k)
        for k, t in trafos.items()
        if bus in (str(t["hv_bus"]), str(t["lv_bus"])) and str(k) not in absent
    ]
    out += [
        str(k)
        for k, c in cables.items()
        if bus in (str(c["from_bus"]), str(c["to_bus"])) and str(k) not in absent
    ]
    out += [
        str(k)
        for k, u in campus["units"].items()
        if str(u["bus"]) == bus and str(k) in built
    ]
    out += [
        str(x["name"]) for x in campus.get("compensation") or [] if str(x["bus"]) == bus
    ]
    if grid_side and str(campus["pcc"]["bus"]) == bus:
        out.append(GRID_FEEDER)
    return out


def kv_of(campus: dict, bus: str) -> float:
    pcc = campus["pcc"]
    if str(pcc["bus"]) == bus:
        return float(pcc["vn_kv"])
    return float(next(b["vn_kv"] for k, b in campus["buses"].items() if str(k) == bus))


def _is_load(campus: dict, feeder: str) -> bool:
    """A unit given by its demand (``p_mw`` and ``pf``), not by a nameplate ``s_mva``."""
    unit = {str(k): u for k, u in campus["units"].items()}.get(feeder)
    return unit is not None and "s_mva" not in unit


def _capacitors(campus: dict) -> set:
    comp = campus.get("compensation") or []
    return {str(x["name"]) for x in comp if x.get("kind") == "capacitor_bank"}


def rated_currents(campus: dict, bus: str) -> dict:
    """
    ``{feeder: kA}`` at rated voltage for the units and compensation at ``bus``: a unit's rated apparent power,
    a load's peak at its power factor, a compensation entry's reactive power.
    A capacitor bank's is without ``CAPACITOR_OVERCURRENT``.
    """
    mva = {
        str(k): value(u["s_mva"]) if "s_mva" in u else value(u["p_mw"]) / value(u["pf"])
        for k, u in campus["units"].items()
        if str(u["bus"]) == bus
    }
    for x in campus.get("compensation") or []:
        if str(x["bus"]) == bus:
            mva[str(x["name"])] = value(x["q_mvar"])
    return {f: s / (math.sqrt(3) * kv_of(campus, bus)) for f, s in mva.items()}


def _quoted(feeder: str) -> str:
    return str(feeder) if feeder is GRID_FEEDER else f"“{feeder}”"


def bank_current(q_mvar: float, kv: float, total_ka: float = 0.0) -> float:
    """The kA that the bay of a capacitor bank or a filter branch carries; ``total_ka`` is its calculated total current."""
    return max(CAPACITOR_OVERCURRENT * q_mvar / (math.sqrt(3) * kv), total_ka)


def bays_for(i_ka: float, entry: dict) -> int:
    """The bays of the library's switchgear ``entry`` that carry ``i_ka``; one where it gives no rated current."""
    if "i_rated_ka" not in entry:
        return 1
    return max(1, math.ceil(i_ka / value(entry["i_rated_ka"]) - 1e-9))


@dataclasses.dataclass(frozen=True)
class BayRule:
    """The rule of the module docstring for one study: its units ever in service, its design margin, who buys the grid-side bay and its grid-code profile."""

    built: frozenset
    margin: float
    grid_side: bool = True
    profile: dict | None = None
    #: The transformers and cables that stand in no period of the study (``never_standing``): no bay.
    absent: frozenset = frozenset()
    #: The file's own ``campus``, before the design: what stands already (``campus_standing``).
    before: dict | None = None

    def amps(self, campus: dict, bus: str, currents: dict) -> dict:
        """``{feeder: kA}`` at ``bus``, the design current; None where neither a load flow nor a rating gives it."""
        rated, out = rated_currents(campus, bus), {}
        for f in _capacitors(campus) & set(rated):
            rated[f] *= CAPACITOR_OVERCURRENT
        for f in feeders(campus, bus, self.built, self.grid_side, self.absent):
            known = [x for x in (currents.get((bus, f)), rated.get(f)) if x is not None]
            nameplate = f in rated and not _is_load(campus, f)
            margin = 0.0 if nameplate else self.margin
            out[f] = max(known) * (1 + margin) if known else None
        return out

    def per_feeder(self, campus: dict, bus: str, entry: dict, currents: dict) -> dict:
        """``{feeder: bays}`` at ``bus`` with the library's switchgear ``entry``."""
        amps = self.amps(campus, bus, currents)
        return {f: bays_for(i_ka or 0.0, entry) for f, i_ka in amps.items()}

    def added(self, campus: dict, bus: str, entry: dict, currents: dict) -> dict:
        """``{feeder: bays}`` that the design adds to the board that stands at ``bus`` (``campus_standing``)."""
        from gridspine.static.campus_standing import added_bays

        bays = self.per_feeder(campus, bus, entry, currents)
        return added_bays(self.before, campus, bus, bays, entry, self.built)

    def count(
        self,
        campus: dict,
        bus: str,
        entry: dict,
        currents: dict,
        standing: bool = False,
    ) -> int:
        """The bays to buy: every bay at ``bus``, or with ``standing`` those the design adds."""
        if standing:
            return max(0, sum(self.added(campus, bus, entry, currents).values()))
        return sum(self.per_feeder(campus, bus, entry, currents).values())

    def added_note(
        self, campus: dict, bus: str, entry: dict, currents: dict, unsolved: int = 0
    ) -> str:
        """What the count of the added bays rests on, in words."""
        from gridspine.static.campus_standing import added_note

        added = self.added(campus, bus, entry, currents)
        said = added_note(self.before, bus, added, self.built)
        return ". ".join(
            x for x in (said, self.note(campus, bus, entry, currents, unsolved)) if x
        )

    def lowest_pu(self, campus: dict, bus: str) -> float:
        """The lowest continuous voltage at ``bus``: the grid code's, else the assumed ``V_MIN_PU``."""
        profile = self.profile or {}
        if str(campus["pcc"]["bus"]) != bus and profile.get("campus_voltage"):
            return float(profile["campus_voltage"]["v_min"])
        try:
            return float(band_for(profile, kv_of(campus, bus))["v_min"])
        except (KeyError, ContractError):  # no profile, or no band for this voltage
            return V_MIN_PU

    def note(
        self, campus: dict, bus: str, entry: dict, currents: dict, unsolved: int = 0
    ) -> str:
        """
        What the count rests on, in words; "" when every feeder has one checked bay. ``unsolved``: the study's
        load-flow cases without a solution.
        """
        if not entry:
            return f"{NOT_CHECKED}: no switchgear rating is chosen"
        if "i_rated_ka" not in entry:
            return f"{NOT_CHECKED}: the library gives no rated current for the chosen switchgear"
        amps, rated = self.amps(campus, bus, currents), rated_currents(campus, bus)
        one, low = value(entry["i_rated_ka"]) * 1e3, self.lowest_pu(campus, bus)
        bays = self.per_feeder(campus, bus, entry, currents)
        units, said = set(map(str, campus["units"])), []
        for f, n in bays.items():
            if n > 1:
                if f not in rated or _is_load(campus, f):
                    why = f"{amps[f] * 1e3:,.0f} A with the {self.margin * 100:g} % margin"
                elif f in _capacitors(campus):
                    why = f"its current can stay as high as {amps[f] * 1e3:,.0f} A"
                elif amps[f] > rated[f]:
                    why = f"its load-flow current is {amps[f] * 1e3:,.0f} A"
                else:
                    why = f"its rated current is {amps[f] * 1e3:,.0f} A"
                said.append(
                    f"{_quoted(f)} has {n} bays: {why}, above the {one:,.0f} A of one bay"
                )
            at_low = rated.get(f, 0.0) * 1e3 / low
            if f in units and at_low > n * one:
                said.append(
                    f"{_quoted(f)} can take {at_low:,.0f} A at the lowest allowed voltage ({low:g} pu), above the "
                    f"{n * one:,.0f} A of its {'bay' if n == 1 else f'{n} bays'}"
                )
        if any(n > 1 for n in bays.values()):
            said.append(
                "Bays side by side share the current only when each has its own cable"
            )
        for name, earth in (campus.get("earthing_transformers") or {}).items():
            if str(earth["bus"]) == bus:
                said.append(
                    f"the earthing transformer {_quoted(str(name))} has no bay of its own in this count"
                )
        unknown = [f for f, i_ka in amps.items() if i_ka is None]
        if unknown:
            names = ", ".join(_quoted(f) for f in unknown[:MOST_NAMES])
            more = len(unknown) - MOST_NAMES
            said.append(
                f"{NOT_CHECKED}: no load flow gives the current of {names}"
                + (f" and {more} more" if more > 0 else "")
            )
        if unsolved:
            said.append(
                f"{NOT_CHECKED} in {unsolved} load-flow case{'' if unsolved == 1 else 's'} without a solution"
            )
        return ". ".join(x[0].upper() + x[1:] if i else x for i, x in enumerate(said))
