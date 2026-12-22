# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""The failure data that OUTAGE-DATA-1 and -4 replaced.

Several tests compare a template's build with a digest recorded on an earlier
master, to prove that some other feature changed nothing. They put these values
back before they compare, so the recorded digest stays and every other
byte is still checked. ``test_template_outage_data.py`` checks today's values.
"""

from __future__ import annotations

FORMER = {
    "site_transformer": (0.005, 72.0),
    "hospital_feeder": (0.01, 8.0),
    "grid_import": (0.002, 12.0),
    "grid_export": (0.002, 12.0),
}


def with_former_outage_data(n):
    """A copy of ``n`` whose replaced links have their former failure data."""
    n = n.copy()
    for link, values in FORMER.items():
        if link in n.links.index:
            n.links.loc[link, ["outage_rate_value", "mttr_hours"]] = values
    return n
