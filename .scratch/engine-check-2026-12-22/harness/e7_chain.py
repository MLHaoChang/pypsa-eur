# ruff: noqa
"""E7 (b): run every step of a project in order, then dump every reader's answer.

    E7_DATA=$D python e7_chain.py <project> <out dir> [read]     ("read": no step is run, only the readers)
"""
import sys
from e7_lib import *

READ = """status:/api/simulation/status solver_config:/api/simulation/solver_config finance:/api/simulation/finance
value_flows_cfg:/api/simulation/commercial/value_flows run_view:/api/results/run-view
cost_breakdown:/api/results/cost_breakdown objective:/api/results/objective_decomposition
carrier_kpis:/api/results/carrier_kpis asset_economics:/api/results/asset_economics
economics_by_carrier:/api/results/economics_by_carrier statistics:/api/results/statistics billing:/api/results/billing
value_flows:/api/results/value_flows lost_load:/api/results/lost_load losses:/api/results/losses
curtailment:/api/results/curtailment emissions:/api/results/emissions energy_flows:/api/results/energy_flows
adequacy:/api/results/adequacy copt:/api/results/copt mc:/api/results/mc fmeca:/api/results/fmeca
fmea_modes:/api/results/fmea_modes eh_study:/api/results/eh_study eh_redundancy:/api/results/eh_redundancy
eh_reference_design:/api/results/eh_reference_design eh_review:/api/results/eh_review
eh_readiness:/api/results/eh_readiness investment_case:/api/results/investment_case
investment_report:/api/results/investment_case/report
loadflow:/api/results/loadflow-view ac_pf:/api/results/ac_pf/status campus:/api/campus-electrical/{n}
island:/api/campus-electrical/{n}/island grid_readiness:/api/campus-electrical/{n}/grid-readiness
control_strategy:/api/campus-electrical/{n}/island/control-strategy cuts:/api/campus-electrical/{n}/island/cuts
flow:/api/projects/{n}/flow study_chain:/api/projects/{n}/study-chain results_summary:/api/projects/{n}/results-summary
compare_state:/api/projects/{n}/compare-state reports:/api/projects/{n}/reports
goal:/api/projects/{n}/flow/reliability_goal prices:/api/results/prices links:/api/network/links
generators:/api/network/generators storage_units:/api/network/storage_units loads:/api/network/loads""".split()


def campus(a, n, body=None):
    code, r = a.post(f"/api/campus-electrical/{n}/draft", {"overwrite": True}, ok=False)
    print("  draft", code, short(r, 250))
    code, r = a.post(f"/api/campus-electrical/{n}/run", body or {"k": 1, "invest": False}, ok=False)
    print("  campus run", code, short(r, 250))
    if code < 400:
        return a.wait(r["id"])["status"]


def power_flow(a):
    a.post("/api/simulation/run_ac_pf", {})
    while a.get("/api/simulation/status").get("running"):
        time.sleep(1)
    return a.get("/api/results/ac_pf/status")


def report(a, n):
    r = a.post(f"/api/projects/{n}/reports/generate", {})
    while (s := a.get(f"/api/projects/{n}/reports/generate/status")).get("status") == "running":
        time.sleep(1)
    return r, s


def steps(a, n, campus_body=None):
    def timed(label, fn):
        t = time.time()
        try:
            r = fn()
            print(f"{label:16} {time.time()-t:6.1f}s", short(r, 260))
        except Exception as exc:
            print(f"{label:16} {time.time()-t:6.1f}s REFUSED", str(exc)[:500])

    timed("solve", lambda: a.solve(n)["status"])
    timed("save", lambda: a.post(f"/api/projects/{n}"))
    if os.environ.get("E7_PF"):  # E7-01: it marks the solve as failed on two templates
        timed("AC power flow", lambda: power_flow(a))
    timed("Monte Carlo", lambda: a.study("mc", {"draws": 500, "seed": 1}).get("status"))
    timed("EH study", lambda: a.study("eh_study", {}).get("status"))
    timed("campus", lambda: campus(a, n, campus_body))
    timed("investment case", lambda: a.study("investment_case", {}).get("status"))
    timed("report", lambda: report(a, n))


def dump(a, n, out):
    out = pathlib.Path(out)
    out.mkdir(parents=True, exist_ok=True)
    for row in READ:
        key, path = row.split(":", 1)
        code, r = a.get(path.format(n=n), ok=False)
        (out / f"{key}.json").write_text(json.dumps({"http": code, "body": r if not isinstance(r, bytes) else None}, indent=1, default=str))
    code, r = a.get("/api/results/workbook.xlsx", ok=False)
    if isinstance(r, bytes):
        (out / "workbook.xlsx").write_bytes(r)


if __name__ == "__main__":
    a, n = App(), sys.argv[1]
    a.post(f"/api/projects/{a.pid(n)}/activate")
    if "read" not in sys.argv[3:]:
        steps(a, n)
    dump(a, n, sys.argv[2])
