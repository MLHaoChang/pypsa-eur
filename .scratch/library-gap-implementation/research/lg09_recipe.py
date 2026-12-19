# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: CC-BY-4.0
"""
LG-09 offline recipe: compare a URDB rate record to the numbers a user reads off
the official tariff leaf.

Pure and offline. The official numbers are the USER's own input (owner decision
LG09-LIPA: no LIPA or URDB value ships). Compares the URDB `rate` of each period
(not `rate + adj`: the adj riders are not on the official schedule leaf) with a
literal tolerance, and returns the mismatching `energy.<period>` / `demand.<period>`
keys, empty when the record agrees.

    python3 lg09_recipe.py record.json official.json
    official.json: {"energy": [USD/kWh per period], "demand": [USD/kW per period]}
"""

from __future__ import annotations

import json
import sys

ENERGY_TOL = 5e-5  # USD/kWh: half of the last published digit (0.0001)
DEMAND_TOL = 5e-3  # USD/kW: half of a cent


def _first_rates(structure) -> list[float]:
    if isinstance(structure, str):
        structure = json.loads(structure)
    return [float(p[0].get("rate") or 0.0) for p in structure]


def compare_to_official(record: dict, official: dict) -> list[str]:
    out: list[str] = []
    for key, field, tol in (
        ("energy", "energyratestructure", ENERGY_TOL),
        ("demand", "demandratestructure", DEMAND_TOL),
    ):
        urdb = _first_rates(record[field])
        want = [float(x) for x in official[key]]
        if len(urdb) != len(want):
            out.append(f"{key}.periods")
            continue
        out += [
            f"{key}.{i}"
            for i, (a, b) in enumerate(zip(urdb, want))
            if round(abs(a - b), 9) > tol
        ]
    return out


if __name__ == "__main__":
    bad = compare_to_official(
        json.load(open(sys.argv[1])), json.load(open(sys.argv[2]))
    )
    print("MATCH" if not bad else "MISMATCH " + ",".join(bad))
    sys.exit(1 if bad else 0)
