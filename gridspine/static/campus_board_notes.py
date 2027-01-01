# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
What the strength of a switchgear board rests on, in words: the two inputs that can make its type too weak.

- **The UPS.** The study assumes that a UPS feeds no fault current (``UPS_K``). The fault levels are calculated once
  more with it feeding what another converter does (``UPS_FEEDS_K``), and a board whose type would then not be enough
  says so.
- **The grid.** A low value for the grid's highest fault level is the unsafe side for a board. Every board whose fault
  level rises with the grid's names the value the study used.
"""

from gridspine.ingest.campus import STATCOM_K
from gridspine.static.branch_years import at_period
from gridspine.static.campus_sc import campus_fault_levels, judge
from gridspine.templates.campus_assets import library_entries, value

#: A UPS that can feed a fault is taken as the other converters are: 1.2 times its rated current, assumed.
UPS_FEEDS_K = STATCOM_K
#: A fault level that rises by less than this share when the grid's doubles does not depend on the grid.
DEPENDS = 1e-3


class BoardNotes:
    """The notes of one finished study. ``study``: the ``campus_invest`` study with its final campus."""

    def __init__(self, study, library):
        self.study, self.library = study, library
        self.f_hz = int(round(float(study.campus.net.f_hz)))
        self._levels = {}

    def _highest(self, **changed) -> dict:
        """``{bus: (Ik'' kA, peak kA)}``, the highest of the periods, with one input changed."""
        key = tuple(changed.items())
        if key not in self._levels:
            out = {}
            for period, units in self.study.installed.items():
                # each period with the transformers and cables in service in it (``static/branch_years``)
                sc = campus_fault_levels(
                    at_period(self.study.campus, period), set(units), **changed
                )
                for r in sc.itertuples(index=False):
                    ik, ip = out.get(str(r.bus), (0.0, 0.0))
                    out[str(r.bus)] = (
                        max(ik, float(r.ikss_max_ka)),
                        max(ip, float(r.ip_max_ka)),
                    )
            self._levels[key] = out
        return self._levels[key]

    def ups(self, bus: str, rated_ka: float, own: bool = False) -> str:
        """
        The UPS sentence of a board of ``rated_ka``, empty where the UPS does not decide whether that is enough.
        ``own``: the rating is the campus file's, not that of a type from the library.
        """
        if "ups" not in set(self.study.campus.units["kind"]):
            return ""
        (ik, ip), (ik_ups, ip_ups) = (
            self._highest()[bus],
            self._highest(ups_k=UPS_FEEDS_K)[bus],
        )
        if (
            not judge(ik, ip, rated_ka, self.f_hz)[0]
            or judge(ik_ups, ip_ups, rated_ka, self.f_hz)[0]
        ):
            return ""
        net = self.study.campus.net
        kv = float(net.bus.loc[net.bus["name"].astype(str) == bus, "vn_kv"].iloc[0])
        strong = [
            value(e["ik_rated_ka"])
            for e in library_entries(self.library, "switchgear", vn_kv=kv)
            if judge(ik_ups, ip_ups, value(e["ik_rated_ka"]), self.f_hz)[0]
        ]
        if own:
            then = f"more than the board's rating of {rated_ka:g} kA allows"
        elif strong:
            then = f"and the board needs the {min(strong):g} kA type"
        else:
            then = "and no type in the library is enough"
        return (
            f"Assumes that the UPS feeds no fault current: the fault level is then {ik:.1f} kA, peak {ip:.1f} kA. If yours "
            f"can, it is {ik_ups:.1f} kA, peak {ip_ups:.1f} kA, {then}"
        )

    def grid(self, bus: str) -> str:
        """The grid sentence, empty for a board that the grid's fault level does not reach."""
        if not (
            self._highest(grid_factor=2.0)[bus][0]
            > self._highest()[bus][0] * (1 + DEPENDS)
        ):
            return ""
        mva = float(self.study.campus.net.ext_grid["s_sc_max_mva"].iloc[0])
        return f"Rests on a grid fault level of at most {mva:,.0f} MVA. Ask the grid operator for the highest value"

    def of(self, bus: str, rated_ka: float, own: bool = False) -> list:
        return [x for x in (self.ups(bus, rated_ka, own), self.grid(bus)) if x]
