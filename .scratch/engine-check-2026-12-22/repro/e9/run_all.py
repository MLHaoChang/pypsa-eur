# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT

"""Run the campus drivers twice on one prepared run: at the chosen hours and
at every hour (``campus_selected.csv`` rewritten; nothing else differs).

    run_all.py <template> <stage>[,<stage>...]     stages: size static bridge vc planning invest
"""
import dataclasses
import json
import shutil
import sys
import time
import warnings
from pathlib import Path

import pandas as pd

warnings.filterwarnings("ignore")
import logging  # noqa: E402
logging.disable(logging.WARNING)
from gridspine.drivers import campus_study as cs  # noqa: E402
from gridspine.ranking.campus import BASE_CRITERIA, ISLAND_CRITERIA  # noqa: E402
from gridspine.static import frequency as F  # noqa: E402

HERE = Path(__file__).resolve().parent / "runs"


def every_hour_run(tid):
    src, dst = HERE / tid / "chosen", HERE / tid / "all"
    if not dst.exists():
        shutil.copytree(src, dst)
        _, pcc = cs.campus_tables(src)
        reasons = ";".join([r for r, _ in BASE_CRITERIA] + [r for r, _ in ISLAND_CRITERIA])
        pcc[["period", "hour"]].assign(reasons=reasons).to_csv(dst / cs.SELECTED_CSV, index=False)
    return dst


def bridge(run):
    """E4 (bridge check), the GFM bridge and E6 only: the campus's own
    study with the seamless events E2, E3, E5 left out (E3-09's ground)."""
    campus = cs.load_run_campus(run)
    req = campus.island["requirements"]
    tables = cs._island_tables(run)
    if req is None or tables is None:
        return "no island requirements"
    hourly, pcc = cs.campus_tables(run)
    hours, tie_open, f0 = cs.island_hours(run), cs._tie_open_hours(pcc), float(campus.net.f_hz)
    full = list(req["scenarios"])
    rows = []
    if "seamless" in full:
        for p, h in hours:
            if (p, h) in tie_open:
                continue
            r, ur, units, soc = F._hour_units(campus, hourly, tables[0], p, h)
            cold = F.cold_gensets(campus, r, ur)
            i4, _ = F._island_start(campus, r, units, cold, False)
            dp = i4.delta_p_ac_mw if i4.viable else -float((r["p_mw"] * (r["status"] == 1)).sum())
            opening = F._at_opening(campus, r, units, cold)
            if not any(u.model == "genset" and u.join_s > 0 for u in opening):
                continue                       # _gfm_bridge gives no row there
            limits, _ = F._limits(campus)
            tr = F.e1_islanding(opening, dp, t_end=20.0, dt=5e-3, f0=f0,
                                floor=F.trip_floor(limits, F.equipment(campus, f0), f0))
            rows += F._gfm_bridge({"period": p, "hour": h, "scenario": "seamless"}, opening, tr, soc)
    req["scenarios"] = [s for s in full if s != "seamless"]
    st = F.campus_frequency_study(campus, hourly, hours, island_unit_hourly=tables[0], f0=f0, dt=5e-3, tie_open=tie_open)
    pd.concat([pd.DataFrame(rows), st.bridge.dropna(axis=1, how="all")]).to_csv(run / "e9_bridge.csv", index=False)
    st.planned.to_csv(run / "e9_planned.csv", index=False)
    st.events.to_csv(run / "e9_events.csv", index=False)
    return f"scenarios {full}"


def planning(run):
    if run.name == "all":
        cs._gc03_hours = lambda rd, periods: {
            p: [("every", int(h)) for h in g[g["converged"].astype(bool)]["hour"]]
            for p, g in pd.read_csv(Path(rd) / cs.LF_PCC_CSV).query("case=='intact'").groupby("period")}
    out = cs.planning_campus(run)
    return {k: out[k] for k in ("verdict", "cases", "failures", "not_converged")}


def size(run):
    out = cs.size_campus(run)
    cs.rate_campus(run)
    return len(out["compliance"])


def vc(run):
    """No shipped profile states a Q(V) droop: ``generic_assumed`` with one, as a project profile."""
    import yaml

    from gridspine.templates.grid_codes import load_grid_code
    d = HERE.parent / "profiles"
    d.mkdir(exist_ok=True)
    p = load_grid_code("generic_assumed", raw=True)
    for k, v in (("q_v_slope_pct", 4.0), ("voltage_deadband_pct", 0.5), ("q_range_ibr", 0.33)):
        p[k] = {"value": v, "clause": "e9 test value", "source": "assumed"}
    (d / "e9_droop.yaml").write_text(yaml.safe_dump(p))
    out = cs.voltage_control_campus(run, "e9_droop", (d,))
    return out["scorecard"].set_index("check").loc["q_v_droop", ["status_as_is", "value", "detail"]].tolist()


STAGES = {
    "size": size,
    "static": lambda r: cs.island_static_campus(r) and "",
    "bridge": bridge,
    "vc": vc,
    "planning": planning,
    "invest": lambda r: cs.invest_campus(r)["unresolved"],
}

if __name__ == "__main__":
    tid = sys.argv[1]
    runs = [HERE / tid / "chosen", every_hour_run(tid)]
    for st in sys.argv[2].split(","):
        for run in runs:
            t = time.time()
            try:
                res = STAGES[st](run)
            except Exception as e:  # noqa: BLE001
                res = f"REFUSED {type(e).__name__}: {e}"
            print(tid, st, run.name, f"{time.time() - t:.0f}s", str(res)[:700], flush=True)
