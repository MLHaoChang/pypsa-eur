# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""The app's side of the runs on the measured year, which the tests do not repeat.

Run once, by hand, from ``pypsa-gui/backend`` in the app's environment, after the
outside figures are committed::

    python -m tests.outside_comparison.outside.run_island_app <inputs.csv.gz>

Prints the totals stored under ``app`` in ``published/island_measured_year.json``
and ``published/island_no_load.json``.
"""

import gzip
import json
import sys

from services.solver_service import SolverConfig
from tests.outside_comparison import test_island as island

# the four weeks and the week did not solve on the outside side
WINDOW = slice(2184, 2256)


def main(inputs: str) -> None:
    opened = gzip.open
    island.gzip.open = lambda _, *a, **k: opened(inputs, *a, **k)
    # the outside solve proves its optimum to 1e-4; the app's default stops at 1 %
    island.SolverConfig = lambda **kw: SolverConfig(mip_gap=1e-4, **kw)
    sized = island.solve(island.year_network(None))
    run = island.solve(island.year_network(island.CASE["notebook_sizes_mw"]))
    diesel = float(run.generators_t.p["diesel"].sum())
    year = {
        "size": {
            "objective_usd": float(sized.objective + sized.objective_constant),
            "diesel_mwh": float(sized.generators_t.p["diesel"].sum()),
            "sizes_mw": {
                **sized.generators.p_nom_opt.to_dict(),
                **sized.storage_units.p_nom_opt.to_dict(),
            },
        },
        "dispatch_at_published_sizes": {
            "objective_usd": float(run.objective),
            "diesel_mwh": diesel,
            "diesel_litres": diesel * 240,
        },
    }
    days = {}
    # litres are the objective: 240 l per MWh, and 36 l for each hour running
    for key, no_load in (("no_running_fuel", 0.0), ("no_load_part", 36.0)):
        full = island.year_network(island.CASE["notebook_sizes_mw"])
        n = full.copy(snapshots=full.snapshots[WINDOW])
        n.generators.loc["diesel", "marginal_cost"] = 240.0
        if no_load:
            n.generators.loc["diesel", "committable"] = True
            n.generators.loc["diesel", "stand_by_cost"] = no_load
        island.solve(n)
        p = n.generators_t.p["diesel"]
        days[f"three_days_{key}"] = {
            "diesel_litres": float(n.objective),
            "diesel_mwh": float(p.sum()),
            "running_hours": float((p > 1e-6).sum()),
        }
    print(json.dumps({"year": year, "days": days}))


if __name__ == "__main__":
    main(sys.argv[1])
