# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
How many switchgear bays a campus bus needs: the one count that the
investment, the joint optimisation and the equipment schedule use.

A **feeder** is one connection at a bus: a transformer, a cable (all its
parallel runs), a unit, a compensation entry, and at the PCC the grid
connection. Each feeder has one bay. A feeder whose design current with the
design margin is above the bay's rated current (``i_rated_ka`` of the
library's switchgear) has as many bays in parallel as carry it. The design
current is the largest one over every hour and case of the study, N-1
included, summed over a cable's runs.

Where the library gives no rated current, the feeder has one bay and the row
says "bay current not checked": that is no pass.
"""

import dataclasses
import math

import pandas as pd

from gridspine.templates.campus_assets import value

#: The feeder of the grid operator's connection at the PCC.
GRID_FEEDER = "grid connection"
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
        .groupby(["bus", "feeder"])["i_ka"]
        .max()
        .to_dict()
    )


def feeders(campus: dict, bus: str, built, grid_side: bool = True) -> list:
    """
    The feeders at ``bus`` of a campus file's ``campus``; of the units only
    those in ``built`` (``campus_invest.ever_built``). ``grid_side`` False
    leaves out the grid connection's bay, which the grid operator then buys.
    """
    trafos, cables = campus.get("transformers") or {}, campus.get("cables") or {}
    out = [
        str(k) for k, t in trafos.items() if bus in (str(t["hv_bus"]), str(t["lv_bus"]))
    ]
    out += [
        str(k)
        for k, c in cables.items()
        if bus in (str(c["from_bus"]), str(c["to_bus"]))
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


@dataclasses.dataclass(frozen=True)
class BayRule:
    """The rule of the module docstring for one study: its units ever in service, its design margin and who buys the grid-side bay."""

    built: frozenset
    margin: float
    grid_side: bool = True

    def per_feeder(self, campus: dict, bus: str, entry: dict, currents: dict) -> dict:
        """``{feeder: bays}`` at ``bus`` with the library's switchgear ``entry``."""
        names = feeders(campus, bus, self.built, self.grid_side)
        if "i_rated_ka" not in entry:
            return dict.fromkeys(names, 1)
        rated = value(entry["i_rated_ka"])
        return {
            f: max(
                1,
                math.ceil(
                    currents.get((bus, f), 0.0) * (1 + self.margin) / rated - 1e-9
                ),
            )
            for f in names
        }

    def count(self, campus: dict, bus: str, entry: dict, currents: dict) -> int:
        return sum(self.per_feeder(campus, bus, entry, currents).values())

    def note(self, campus: dict, bus: str, entry: dict, currents: dict) -> str:
        """What the count rests on, in words; "" when every feeder has one checked bay."""
        if "i_rated_ka" not in entry:
            return (
                f"{NOT_CHECKED}: the library gives no rated current for {entry['id']}"
            )
        amps = value(entry["i_rated_ka"]) * 1e3
        unknown = [
            f
            for f in feeders(campus, bus, self.built, self.grid_side)
            if (bus, f) not in currents
        ]
        if unknown:
            return (
                f"{NOT_CHECKED}: no load flow gives the current of {', '.join(unknown)}"
            )
        return "; ".join(
            f"{f} has {n} bays: {currents[bus, f] * 1e3:.0f} A with the {self.margin * 100:g} % margin is above "
            f"the {amps:.0f} A of one"
            for f, n in self.per_feeder(campus, bus, entry, currents).items()
            if n > 1
        )
