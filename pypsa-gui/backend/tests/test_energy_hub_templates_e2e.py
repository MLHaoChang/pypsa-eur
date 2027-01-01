"""
P20 — every Energy Hub feature on every EH template, through the real HTTP
API (no stubbed driver): project from template → readiness → full-pipeline
study with the template's recommended settings → report + JSON export →
Class-C FMEA sweep with the template's stress registry.
"""
from __future__ import annotations

import os
import pathlib
import sys
import time

import pytest

BACKEND = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND / "project_templates"))
import eh_templates as T  # noqa: E402
from tests._year_base import YEAR_BASE, build_for_solve  # noqa: E402

ALL_STAGES = ["apply_pack", "ens_solve", "frontier", "mc_certify", "fmea_top",
              "redundancy", "levers", "dtc_stress", "dtc_planning", "assemble"]
BUDGET = 60
# The adequacy study needs a site with load; a generation-only template (the
# IPP plant) is covered by test_eh_ipp.py instead.
STUDY_IDS = sorted(t for t in T.BUILDERS
                   if not T.TEMPLATE_META.get(t, {}).get("generation_only"))
# A year-base template's full study is about 20 year solves, too long for CI,
# so it runs only under the year-budget opt-in (owner decision G2P-10-E2E-1);
# CI keeps its one-period readiness and feasibility checks.
_YEAR_BASE_OPT_IN = [pytest.mark.slow, pytest.mark.skipif(
    os.environ.get("PYPSA_GUI_YEAR_BUDGET_LIVE") != "1",
    reason="Explicit year-budget live opt-in required (year-base full study)")]
STUDY_PARAMS = [pytest.param(t, marks=_YEAR_BASE_OPT_IN) if t in YEAR_BASE else t
                for t in STUDY_IDS]


def _poll(client, url, timeout=1800.0):
    deadline = time.monotonic() + timeout
    last_state = "no response"
    while time.monotonic() < deadline:
        r = client.get(url)
        if r.status_code == 200:
            payload = r.json()
            last_state = payload.get("status")
            if last_state != "running":
                return payload
        else:
            last_state = f"HTTP {r.status_code}"
        time.sleep(0.2)
    raise AssertionError(f"{url} never finished after {timeout:g} seconds (last state: {last_state})")


def _project_from_template(client, tmp_path, monkeypatch, tid):
    from routers import projects as P
    src = tmp_path / tid
    src.mkdir()
    build_for_solve(T, tid).export_to_netcdf(str(src / "network.nc"))
    T.write_sidecars(src, tid)
    monkeypatch.setattr(P, "_PROJECT_TEMPLATES_DIR", tmp_path)
    r = client.post(f"/api/projects/from_template/{tid}",
                    params={"name": f"e2e_{tid}"})
    assert r.status_code == 200, r.text
    return r.json().get("name", f"e2e_{tid}")


def _network_fingerprint():
    from services.pypsa_service import PyPSAService
    n = PyPSAService.get_network()
    return (tuple(n.generators.index), tuple(n.links.index),
            tuple(n.links["p_nom"].round(6)),
            tuple(n.links.get("p_max_pu", n.links["p_nom"] * 0).round(6)),
            tuple(n.loads.index))


# template-e2e 22 S3 (GK A): on the H2 hubs only the default storage_duration
# lever runs; it re-specifies the candidate bess_new, which no rung builds, so
# the rows tie. They used to differ only by lengthening the fixed site_battery.
LEVERS_TIE: dict[str, str] = {
    "eh_h2_hub": "lever options did not differentiate cost_at_target_eur",
    "eh_h2_hub_staged": "lever options did not differentiate cost_at_target_eur",
    # The same tie since the plan is sized at the real rate (REAL-RATE-1).
    "eh_ammonia_staged": "lever options did not differentiate cost_at_target_eur",
}


def _assert_levers_tie(section: dict, note: str) -> None:
    """The honest tie, pinned: solved rows, one cost, the fixed battery kept."""
    assert (section["status"], section["note"]) == ("not_established", note)
    table = section["payload"] or {}
    assert int(table.get("comparable_solved") or 0) >= 2, table
    costs = [o["cost_at_target_eur"] for o in table["options"]]
    assert costs and all(c == pytest.approx(costs[0], rel=1e-9) for c in costs), costs
    for o in table["options"]:
        assert "site_battery" in o["applied"]["kept_storage"], o["applied"]
        applied = o["applied"]["applied_storage"]
        assert applied and all(a.startswith("bess_new") for a in applied), applied


@pytest.mark.live_solve
@pytest.mark.parametrize("tid", STUDY_PARAMS)
def test_every_feature_on_the_template(tid, client, tmp_path, monkeypatch,
                                       tmp_projects_dir):
    from services import solver_service
    from services.solver.process_uc import process_committable
    checks = []
    run_check = solver_service._run_process_uc_check
    monkeypatch.setattr(solver_service, "_run_process_uc_check",
                        lambda *a: checks.append(run_check(*a)) or checks[-1])
    name = _project_from_template(client, tmp_path, monkeypatch, tid)
    if len(process_committable(T.BUILDERS[tid]())):
        # Every stage at once is some 24 solves, minutes each with real starts and stops: this test asks for the
        # relaxed method, and with it its start and stop check. The default has its own (`test_real_starts_plan`).
        cfg = client.get("/api/simulation/solver_config").json()
        put = client.put("/api/simulation/solver_config", json={**cfg, "process_uc": "linearised"})
        assert put.status_code == 200, put.text
    meta = client.get(f"/api/projects/{name}/eh_template").json()
    body = {"archetype": meta["recommended_archetype"], "stages": ALL_STAGES,
            "budget_solves": BUDGET}
    if meta["pack_overrides"]:
        body["pack_overrides"] = meta["pack_overrides"]
    if meta.get("dtc_attribution"):
        body["dtc_attribution"] = meta["dtc_attribution"]

    # 1. readiness predicts that every requested stage runs
    params = {"archetype": body["archetype"], "budget_solves": BUDGET,
              "stages": ",".join(ALL_STAGES)}
    if "dtc_attribution" in body:
        params["dtc_attribution"] = body["dtc_attribution"]
    ready = client.get("/api/results/eh_readiness", params=params).json()
    predicted = {r["stage"]: r["prediction"] for r in ready["stages"]}
    assert set(predicted.values()) <= {"run"}, predicted

    # 2. the study, on a private copy of the session network
    before = _network_fingerprint()
    r = client.post("/api/results/eh_study", json=body)
    assert r.status_code == 200, r.text
    study = _poll(client, "/api/results/eh_study")
    assert study["status"] == "done", study.get("error")
    assert _network_fingerprint() == before          # P10 isolation

    # 3. the report — every stage ran, budget honoured, sections honest
    report = client.get("/api/results/eh_reference_design")
    assert report.status_code == 200
    rep = report.json()
    stages = {s["stage"]: s for s in rep["pipeline"]["stages"]}
    assert all(stages[s]["status"] == "run" for s in ALL_STAGES), stages
    charged = sum(int(s.get("solves_charged") or 0) for s in stages.values())
    assert charged == rep["pipeline"]["solves_consumed"] <= BUDGET
    for section, status in rep["completeness"].items():
        assert status in ("ok", "skipped", "not_established"), section
        if status == "not_established":
            assert rep["sections"][section]["note"], section
    for must in ("target", "cost", "sizing", "frontier", "fmea_top",
                 "redundancy", "levers", "dtc", "certification"):
        if must == "levers" and tid in LEVERS_TIE:
            _assert_levers_tie(rep["sections"]["levers"], LEVERS_TIE[tid])
            continue
        assert rep["completeness"][must] == "ok", (
            must, rep["sections"][must].get("note"))
    cert = rep["sections"]["certification"]["payload"] or {}
    assert rep["certified"] is (True if cert.get("verdict") == "pass"
                                else (None if cert.get("verdict") is None
                                      else False))
    if meta.get("dtc_attribution") == "per_load":
        assert rep["sections"]["dtc"]["payload"]["attribution"] == "per_load"
    if body["archetype"] == "weak_flexible":
        assert rep["completeness"]["gates"] == "ok"          # SCR inputs tagged

    # The binary check of process units runs on the study's main solve, whose copy the results serve,
    # and not on the trial solves, whose own results are thrown away.
    served = client.get("/api/results/process_uc_check")
    if checks:
        assert served.status_code == 200 and served.headers["X-Results-Source"] == "study"
        assert served.json()["message"] == checks[0]["message"]
        assert served.json()["periods"] and len(checks) == 1
    else:
        assert served.status_code == 204

    # 4. the Class-C FMEA sweep with the template's own registry
    reg = client.get(f"/api/projects/{name}/stress_scenarios").json()
    assert reg["error"] is None and reg["scenarios"]
    r = client.post("/api/results/fmea_sweep", json={"scenarios": reg["scenarios"]})
    assert r.status_code == 200, r.text
    sweep = _poll(client, "/api/results/fmea_sweep")
    assert sweep["status"] == "done", sweep
    modes = client.get("/api/results/fmea_modes").json()["per_mode"]
    classes = {m["failure_class"] for m in modes}
    assert {"B", "C"} <= classes
    assert sum(m["failure_class"] == "C" for m in modes) == len(reg["scenarios"])
    assert _network_fingerprint() == before          # sweep restores base
