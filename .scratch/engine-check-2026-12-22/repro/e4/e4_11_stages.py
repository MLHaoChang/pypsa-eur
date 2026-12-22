# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""E4-11: a staged plan is certified on its average year. The hospital's feeder
hours are 0 in the first stage (no load yet) and 4.38 h/yr in the second."""

import logging

import numpy as np
import pandas as pd

logging.disable(logging.WARNING)
from tests.test_energy_hub_critical_feeder import (
    _hub_with_one_critical_feeder,
    _pack,
    _run,
    _staged,
)

if __name__ == "__main__":
    n = _staged(_hub_with_one_critical_feeder(feeder_rate=0.0005))
    n.loads_t.p_set = pd.DataFrame(
        {"hospital": np.r_[np.zeros(168), np.full(168, 10.0)]}, index=n.snapshots
    )
    r = _run(n, _pack(3.0))
    s = r.sections["certification"]
    p = s.payload
    print("goal 3 h/yr, verdict", p["verdict"], "shown", p["lole_h_per_year"], "h/yr")
    years = {2030: 5.0, 2035: 10.0}
    for k, v in p["by_period"].items():
        print("  stage", k, v["lole_hours"] / years[int(k)], "h in each of its years")
    print(
        "  note",
        s.note,
        "|",
        {
            k: v
            for k, v in p.items()
            if "stage" in k or "period" in k and k != "by_period"
        },
    )
