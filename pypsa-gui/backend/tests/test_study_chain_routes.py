"""The study chain's read route, its bundle round trip, and Guided/Expert parity (DC chain 01).

Expert reads `GET /api/projects/{name}/study-chain`; Guided reads the project
flow, whose readiness section carries one `study_chain` row per stage. Both
derive from `services.study_chain.chain_state`, pinned equal here.
"""
from __future__ import annotations

import json

from services import flow_service, study_chain
from services.study_chain import record as R

LEDGER = [{"item": "pue", "value": 1.3, "source": "template"}]


def _seed(d):
    (d / "eh_template.json").write_text(json.dumps({"template": "eh_datacenter",
                                                    "ledger": LEDGER}))
    study_chain.record_stage(d, "inputs", status="done", ledger_items=["pue"],
                             artefacts=[{"kind": "table", "id": "gaps-1"}],
                             assumptions=[{"item": "pue", "provenance": "library",
                                           "moves_result": True}])
    study_chain.record_stage(d, "load", status="done",
                             artefacts=[{"kind": "series", "id": "load-1"}])
    study_chain.record_stage(d, "ram", status="skipped", reason="no failure data")
    study_chain.record_stage(d, "planning", status="done",
                             constraints_out=[{"key": "gfm_mva_min", "direction": "floor",
                                               "value": 4, "source": "rbd"}])


def test_route_reads_every_stage(client, api_project, project_storage_dir):
    name = api_project("chain_read")
    r = client.get(f"/api/projects/{name}/study-chain")
    assert r.status_code == 200, r.text
    assert r.json()["started"] is False
    _seed(project_storage_dir(name))
    body = client.get(f"/api/projects/{name}/study-chain").json()
    assert body["started"] is True
    assert [s["stage"] for s in body["stages"]] == list(R.STAGES)
    st = {s["stage"]: s["status"] for s in body["stages"]}
    assert st["inputs"] == st["load"] == "done"
    assert st["ram"] == "skipped"
    # planning ran before time_base: out of date, its record still returned.
    assert st["planning"] == "out_of_date"
    plan = next(s for s in body["stages"] if s["stage"] == "planning")
    assert plan["record"]["constraints_out"][0]["key"] == "gfm_mva_min"


def test_route_is_project_scoped(client):
    r = client.get("/api/projects/no_such_project/study-chain")
    assert r.status_code == 404


def test_records_round_trip_through_bundle_export_and_import(
        client, api_project, project_storage_dir):
    name = api_project("chain_bundle")
    src = project_storage_dir(name)
    _seed(src)
    before = client.get(f"/api/projects/{name}/study-chain").json()
    r = client.get(f"/api/projects/{name}/bundle")
    assert r.status_code == 200
    r = client.post("/api/projects/import_bundle?name=chain_bundle_imported",
                    files={"file": ("c.pypsaproj.zip", r.content, "application/zip")})
    assert r.status_code in (200, 201), r.text
    imported = r.json().get("imported") or "chain_bundle_imported"
    after = client.get(f"/api/projects/{imported}/study-chain").json()
    assert after == before
    assert study_chain.stored_records(project_storage_dir(imported)) == \
        study_chain.stored_records(src)


def test_guided_flow_rows_and_expert_route_read_the_same_record(
        client, api_project, project_storage_dir):
    name = api_project("chain_parity")
    d = project_storage_dir(name)
    assert flow_service.study_chain_items(d) == []
    _seed(d)
    expert = client.get(f"/api/projects/{name}/study-chain").json()["stages"]
    guided = flow_service.study_chain_items(d)
    assert [i["code"] for i in guided] == [f"study_chain_{s['stage']}" for s in expert]
    for item, stage in zip(guided, expert):
        assert item["_value"].split("|")[0] == stage["status"]
        assert item["source"] == "study_chain"
        assert item["target"]["section"] == "readiness"
        assert item["blocking"] is False
        assert item["severity"] == ("warning" if stage["status"] in ("out_of_date", "failed")
                                    else "info")
    by = {i["code"]: i["message"] for i in guided}
    assert by["study_chain_ram"] == "Study step 4, Reliability (RAM): skipped: no failure data."
    assert "out of date" in by["study_chain_planning"]
    assert "results are kept" in by["study_chain_planning"]
    # An edit marks both views alike.
    (d / "eh_template.json").write_text(json.dumps(
        {"template": "eh_datacenter", "ledger": [dict(LEDGER[0], value=1.5)]}))
    expert = client.get(f"/api/projects/{name}/study-chain").json()["stages"]
    guided = flow_service.study_chain_items(d)
    assert [i["_value"].split("|")[0] for i in guided] == [s["status"] for s in expert]
    assert expert[0]["status"] == "out_of_date"


def test_project_flow_carries_the_stage_rows(client, api_project, project_storage_dir):
    """The rows reach the Guided flow payload itself, filed under readiness."""
    name = api_project("chain_flow")
    _seed(project_storage_dir(name))
    client.post(f"/api/projects/{name}/load")
    r = client.get(f"/api/projects/{name}/flow")
    assert r.status_code == 200, r.text
    items = [i for s in r.json()["sections"] for i in s["items"]
             if i["source"] == "study_chain"]
    assert len(items) == len(R.STAGES)
    assert {i["target"]["section"] for i in items} == {"readiness"}
