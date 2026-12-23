# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""The page's state for eh_datacenter from a real run: study, then the joint optimisation in run_milp."""

import json, shutil, sys, warnings, logging, time
from pathlib import Path

warnings.filterwarnings("ignore")
logging.disable(logging.WARNING)
from gridspine.drivers import campus_study as cs
from services import campus_electrical_service as ce
from services.adequacy import grid_readiness as G


def main():
    S = Path(__file__).parent
    nc = S.parent / "nine2/in/eh_datacenter.nc"
    d = S / "campus"
    shutil.rmtree(d, ignore_errors=True)
    run = d / "run"
    run.mkdir(parents=True)
    spec = cs.draft_from_project(nc).spec
    cs.prepare_campus(run, spec, nc)
    cs.rank_campus(run)
    cs.size_campus(run)
    meta = cs.planning_campus(run, workers=1)
    (run / ce.PLANNING_META).write_text(
        json.dumps({k: v for k, v in meta.items() if k != "table"}, default=str)
    )
    cs.invest_campus(run, workers=1)
    m = d / "run_milp"
    shutil.copytree(run, m)
    t = time.time()
    out = cs.invest_campus(m, method="milp", workers=1)
    (m / ce.MILP_SUMMARY_FILE).write_text(
        json.dumps(
            {"summary": out["summary"], "fallback": out["fallback"]}, default=str
        )
    )
    print(
        "joint",
        round(time.time() - t),
        "s",
        json.dumps(out["summary"], default=str),
        flush=True,
    )
    r = ce._results(run)
    milp = ce._milp_results(m)
    print({k: type(v).__name__ for k, v in r.items()})
    (S / "state.json").write_text(json.dumps({"results": r, "milp": milp}, default=str))


main()
