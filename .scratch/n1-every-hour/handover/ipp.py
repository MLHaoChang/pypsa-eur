# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
import sys, time
from pathlib import Path
from gridspine.drivers import campus_study as cs

if __name__ == "__main__":
    t = time.time()
    r = cs.planning_campus(Path(sys.argv[1]), workers=4)
    print(
        "RESULT IPP N-1 4 processes",
        r["verdict"],
        r["cases"],
        r["failures"],
        r["hours_judged"],
        r["hours_total"],
        round(time.time() - t),
        "s",
    )
