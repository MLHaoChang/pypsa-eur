# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""What a tank for liquefied gas (LNG) on the site costs (owner, GAS-TANK-PRICE-1).

Four built or tendered tanks whose cost is published, in the euros of one year;
between two of them the cost follows a straight line on logarithmic axes. Outside
their sizes there is no price. Every figure is an assumption that can be changed."""

from __future__ import annotations

import math
from bisect import bisect_right
from dataclasses import dataclass

#: The year whose euros ``cost`` is in.
MONEY_YEAR = 2025

#: Consumer prices of the euro area, all items, yearly average, 2015 = 100 (Eurostat, prc_hicp_aind, CP00).
HICP = {
    2012: 98.05,
    2015: 100.0,
    2016: 100.23,
    2021: 107.78,
    2025: 128.75,
}

#: MWh in a tonne of LNG at the lower heating value: 49.1 MJ/kg (Regulation (EU) 2023/1805, Annex II).
MWH_PER_T = 49.1 / 3.6
#: MWh in a m³ of LNG.
MWH_PER_M3 = 6.172
#: The part of a full tank that can be used: 255 of 318 t (Danish Maritime Authority, North European LNG
#: infrastructure project, 2012, table 39).
USABLE = 255.0 / 318.0

#: Upkeep a year as a share of the cost, and the lifetime in years: both assumed. The only published lifetime is
#: 40 years, for ship terminals.
UPKEEP = 0.03
LIFETIME_Y = 20.0
#: What evaporates a day as a share of the tank; it is burnt or lost, and counts in the cost of the gas only.
BOIL_OFF_PER_DAY = 0.0015

#: The published costs differ by this much from the line: Europe, and up to the second figure in the USA.
RANGE = (0.5, 2.0)
RANGE_USA_HIGH = 2.8

#: Tonnes of LNG on the site from which the first and the second level of the Seveso rules apply (Directive
#: 2012/18/EU, Annex I, part 2, no. 18), counted on a full tank.
SEVESO_T = (50.0, 200.0)


@dataclass(frozen=True)
class Point:
    """One published cost: ``millions`` in ``currency`` of ``year``; ``per_eur``: that currency for one euro, the
    ECB's monthly average; ``note``: what the source says or leaves open."""

    volume_m3: float
    millions: float
    currency: str
    per_eur: float
    year: int
    source: str
    note: str

    @property
    def eur(self) -> float:
        return self.millions * 1e6 / self.per_eur * HICP[MONEY_YEAR] / HICP[self.year]


POINTS = (
    Point(55.0, 0.6, "EUR", 1.0, 2021, "RSE for ARERA, June 2021, section 5.2",
          "The source does not say whether the volume is net or gross."),
    Point(500.0, 45.0, "SEK", 8.8503, 2012, "Danish Gas Technology Centre, LNG - Status in Denmark, May 2012, table 25 (Stockholm Gas)",
          "Without ground works and foundation, with a gas-air mixing plant; net or gross volume not said."),
    Point(1400.0, 11.0, "EUR", 1.0, 2016, "Raahe, Finland, turnkey contract, September 2016", "Net volume."),
    Point(4000.0, 35.0, "USD", 1.1235, 2015, "World Bank, October 2015, p. 58",
          "The source does not say whether the volume is net or gross."),
)  # fmt: skip


def volume_m3(usable_mwh: float) -> float:
    """The tank that holds ``usable_mwh`` above what always stays in it."""
    return usable_mwh / (MWH_PER_M3 * USABLE)


def tonnes_full(usable_mwh: float) -> float:
    return usable_mwh / USABLE / MWH_PER_T


def cost(usable_mwh: float) -> float | None:
    """The cost of the tank in euros of ``MONEY_YEAR``; None outside the published sizes."""
    v = volume_m3(usable_mwh)
    sizes = [p.volume_m3 for p in POINTS]
    if not sizes[0] * (1 - 1e-9) <= v <= sizes[-1] * (1 + 1e-9):
        return None
    i = min(max(bisect_right(sizes, v), 1), len(sizes) - 1)
    a, b = POINTS[i - 1], POINTS[i]
    share = math.log(v / a.volume_m3) / math.log(b.volume_m3 / a.volume_m3)
    return math.exp(math.log(a.eur) + share * math.log(b.eur / a.eur))


def priced_mwh() -> tuple[float, float]:
    """The smallest and the largest usable content with a price."""
    per_m3 = MWH_PER_M3 * USABLE
    return POINTS[0].volume_m3 * per_m3, POINTS[-1].volume_m3 * per_m3


def seveso_level(usable_mwh: float) -> int:
    """0, 1 or 2: the level of the Seveso rules the full tank reaches by itself."""
    return sum(tonnes_full(usable_mwh) >= t for t in SEVESO_T)
