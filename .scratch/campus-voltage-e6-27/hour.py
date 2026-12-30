"""E6-27: the staged data centre's worst hour again, and each cure (see NOTES.md). `python hour.py <run folder>`"""

import copy
import sys
from pathlib import Path

import pandas as pd
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from gridspine.ingest.campus import build_campus  # noqa: E402
from gridspine.static.campus_flow import solve_cases  # noqa: E402

run = Path(sys.argv[1])
spec = yaml.safe_load((run / "campus_invested.yaml").read_text())
hourly = pd.read_csv(run / "campus_hourly.csv")
dispatch = pd.read_csv(run / "campus_invest_dispatch.csv")
SITE = ["SITE_TRANSFO", "SITE_TRANS_2", "SITE_TRANS_3"]


def tapped(names, percent):
    """The campus with these transformers' HV voltage lowered by a tap."""
    out = copy.deepcopy(spec)
    for t in names:
        out["campus"]["transformers"][t]["vn_hv_kv"]["value"] *= 1 - percent / 100
    return build_campus(out)


def solve(campus, period, hour, ups=None, steps=0):
    rows = hourly[(hourly.period == period) & (hourly.hour == hour)]
    d = dispatch[(dispatch.period == period) & (dispatch.hour == hour)]
    if ups is None:
        ups = float(d[d.kind == "inverters"].q_mvar.sum())
    q = {
        "sgen_q": {"UPS_BATTERY": ups, "ROOFTOP_PV": 0.0},
        "shunt_step": {"CAP_1": steps},
    }
    out = solve_cases(campus, rows, setpoints=q)["N-1:SITE_TRANSFO"]
    return float(out.bus.set_index("bus").vm_pu["IT_BUS"]), out.pcc_q_mvar


asis = build_campus(spec)
for tag, campus, more in [
    ("none", asis, {}),
    ("UPS 1.5 Mvar", asis, {"ups": 1.5}),
    ("UPS 2 Mvar", asis, {"ups": 2.0}),
    ("bank, 1 step", asis, {"steps": 1}),
    ("bank, 2 steps", asis, {"steps": 2}),
    ("site transformers 1.25 %", tapped(SITE, 1.25), {}),
    ("site transformers 2.5 %", tapped(SITE, 2.5), {}),
    ("import transformer 1.25 %", tapped(["GRID_IMPORT"], 1.25), {}),
]:
    v, q = solve(campus, 2035, 24, **more)
    print(f"{tag:28s}{v:.5f} pu {q:7.2f} Mvar")
low = {h: solve(asis, 2035, h)[0] for h in hourly[hourly.period == 2035].hour.unique()}
low = {int(h): v for h, v in low.items() if v < 0.95}
print(len(low), "hours below 0.95 pu:", sorted(low))
print(
    f"lowest of them with one step of the bank: {min(solve(asis, 2035, h, steps=1)[0] for h in low):.5f} pu"
)
