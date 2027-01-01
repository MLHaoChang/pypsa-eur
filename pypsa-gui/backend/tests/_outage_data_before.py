# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""The failure data that OUTAGE-DATA-1 and ASSUMED-RANGE-1 replaced.

Several tests compare a template's build with a digest recorded on an earlier
master, to prove that some other feature changed nothing. They put these values
back before they compare, so the recorded digest stays and every other
byte is still checked. ``test_template_outage_data.py`` checks today's values.
"""

from __future__ import annotations

FORMER = {"site_transformer": (0.005, 72.0), "hospital_feeder": (0.01, 8.0)}

# The two links' good case as one typed value: the share out of 1/65 a year x 1,178.5 h, and of 1 km of cable
# (1/49.4 x 95.5) with two terminations (1/3300 x 25).
PUBLISHED = {
    "site_transformer": (0.002065448, 1178.5),
    "hospital_feeder": (0.000222365, 93.4506),
}

OWN_COLS = [
    "failures_per_year_good",
    "repair_hours_good",
    "failures_per_year_bad",
    "repair_hours_bad",
]

# The typed values of the machines that now name a class; the others had none.
FORMER_OF_CLASS = {
    "gas_engine": (0.03, 24.0),
    "diesel_engine": (0.05, 48.0),
    "electrolyser": (0.04, 48.0),
    "fuel_cell": (0.05, 36.0),
    "grid_connection": (0.002, 12.0),
    "grid_connection_without_transformer": (0.002, 12.0),
}


def with_former_outage_data(n, *, links=FORMER):
    """A copy of ``n`` whose components have their former failure data, and no class. ``links=PUBLISHED``: the site
    transformer and the hospital feeder at their good case, for a test of those two alone."""
    n = n.copy()
    for frame in (n.generators, n.links, n.storage_units, n.stores):
        for name, key in frame.get("outage_range", {}).items():
            if key in FORMER_OF_CLASS:
                frame.loc[name, ["outage_rate_value", "mttr_hours"]] = FORMER_OF_CLASS[
                    key
                ]
        frame.drop(columns=["outage_range", *OWN_COLS], errors="ignore", inplace=True)
    for link, values in links.items():
        if link in n.links.index:
            n.links.loc[link, ["outage_rate_value", "mttr_hours"]] = values
    return n
