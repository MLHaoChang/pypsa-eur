# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""sites.py <label> <template>: draft, prepare, rank, size, N-1 and least-cost purchase with the package on PYTHONPATH."""

import json, shutil, sys, time, warnings, logging
from pathlib import Path

warnings.filterwarnings("ignore")
logging.disable(logging.WARNING)
import pandas as pd
from gridspine.drivers import campus_study as cs


def main():
    S = Path(__file__).parent
    label, tid = sys.argv[1:3]
    run = S / label / tid
    shutil.rmtree(run, ignore_errors=True)
    run.mkdir(parents=True)
    nc = S / "in" / f"{tid}.nc"
    o = {"tid": tid}
    kw = {"workers": 2} if label == "after" else {}
    try:
        spec = cs.draft_from_project(nc).spec
        cs.prepare_campus(run, spec, nc)
        cs.rank_campus(run)
        cs.size_campus(run)
    except Exception as e:
        o["prep_error"] = str(e)[:300]
        print(json.dumps(o))
        return
    for step, f in (("n1", cs.planning_campus), ("buy", cs.invest_campus)):
        t = time.time()
        try:
            r = f(run, **kw)
        except Exception as e:
            o[step] = {"error": f"{type(e).__name__}: {e}"[:300]}
            continue
        if step == "n1":
            t_ = pd.read_csv(run / cs.PLANNING_CSV)
            bad = t_[t_["verdict"].astype(str) == "fail"]
            o[step] = {
                "verdict": r["verdict"],
                "cases": r["cases"],
                "failures": r["failures"],
                "bad": sorted(
                    {f"{p}:{c}" for p, c in zip(bad["period"], bad["contingency_id"])}
                ),
                "s": round(time.time() - t),
            }
        else:
            inv = r["investment"]
            inv = inv[inv["status"].isin(["chosen", "unresolved"])]
            c = r["compliance"].set_index("check")
            o[step] = {
                "bought": sorted(
                    f"{int(p) if p == p else ''}:{n}={int(u) if u == u else ''}x{l}{'!' if s == 'unresolved' else ''}"
                    for p, n, u, l, s in zip(
                        inv["invest_period"],
                        inv["need"],
                        inv["units"],
                        inv["library_id"],
                        inv["status"],
                    )
                ),
                "eur_a": round(float(r["cost"]["annualised_eur_per_a"].sum())),
                "checks": {
                    k: [a, b]
                    for k, a, b in zip(
                        c.index, c["status_as_is"], c["status_with_measures"]
                    )
                },
                "unresolved": [u["reason"][:200] for u in r["unresolved"]]
                if not isinstance(r["unresolved"], pd.DataFrame)
                else r["unresolved"].astype(str).values.tolist(),
                "s": round(time.time() - t),
            }
    (S / label / f"{tid}.json").write_text(json.dumps(o, indent=1, default=str))
    print(json.dumps(o, default=str))


if __name__ == "__main__":
    main()
