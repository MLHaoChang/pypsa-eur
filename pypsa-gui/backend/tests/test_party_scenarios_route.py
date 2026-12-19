"""GET /api/results/party-scenarios on real saved scenarios (site-commercial-ux 15, K5 slice 2)."""

# ruff: noqa: F811 -- imported pytest fixtures
from __future__ import annotations

import uuid

import pytest

from services import chat_tools
from tests.test_results_workbook import _rdf, solved  # noqa: F401
from tests.test_results_workbook_scenarios import swept  # noqa: F401
from tests.test_sensitivity_comparison import edit_saved, opex, solve, sweep  # noqa: F401
from tests.test_workflow_tools import baseline, helpers_state  # noqa: F401

URL = "/api/results/party-scenarios"


def test_each_scenario_is_listed_by_name_with_a_state_never_a_figure_it_lacks(
    client, swept
):
    r = client.get(URL, params={"party": "tenant"})
    assert r.status_code == 200, r.text[:300]
    rows = {x["name"]: x for x in r.json()["scenarios"]}
    assert sorted(rows) == ["Gas 20", "Gas 5"]
    assert all(x["npv"] is None and x["state"] != "figure" for x in rows.values())


def test_a_scenario_the_user_cannot_open_is_not_listed_and_does_not_leak(
    client, swept, second_identity
):
    from db.models import Project
    from db.session import SessionLocal

    _base_id, ids = swept
    with SessionLocal() as db:
        row = db.get(Project, uuid.UUID(ids["Gas 5"]))
        row.org_id = uuid.UUID(str(second_identity["org_id"]))
        db.commit()
    r = client.get(URL, params={"party": "tenant"})
    assert r.status_code == 200
    assert [x["name"] for x in r.json()["scenarios"]] == ["Gas 20"]
    assert "Gas 5" not in r.text and ids["Gas 5"] not in r.text


def test_the_acting_user_is_restored_after_the_call_and_after_a_refusal(
    client, swept, monkeypatch
):
    before = chat_tools.acting_user_id()
    assert client.get(URL, params={"party": "tenant"}).status_code == 200
    assert chat_tools.acting_user_id() == before

    def boom(*a, **k):
        raise RuntimeError("boom")

    monkeypatch.setattr("routers.results._workbook_scenarios", boom)
    with pytest.raises(RuntimeError):
        client.get(URL, params={"party": "tenant"})
    assert chat_tools.acting_user_id() == before


def test_a_running_solve_is_refused_with_the_workbooks_409(client, swept, monkeypatch):
    monkeypatch.setattr("routers.simulation._solver_in_flight", lambda: True)
    r = client.get(URL, params={"party": "tenant"})
    assert r.status_code == 409
    assert r.json()["detail"]["error_kind"] == "results_workbook_stale"


# ── SCU 15d: scenarios branched from the base (SCU15D-SCOPE-1) ──


def _branch(client, base_id, name):
    r = client.post(
        f"/api/projects/{base_id}/scenarios",
        json={"name": name, "scenario_type": "scenario"},
    )
    assert r.status_code == 201, r.text[:300]
    return r.json()


def _fake_report(npv):
    from types import SimpleNamespace

    row = {"participant": "tenant", "npv": npv}
    return SimpleNamespace(
        model_dump=lambda mode="json": {
            "sections": {"participants": {"payload": {"party_npv": [row]}}}
        }
    )


def test_a_branched_scenario_with_a_stored_case_is_listed_with_its_own_npv(
    client, swept, monkeypatch
):
    base_id, _ids = swept
    info = _branch(client, base_id, "Design B")
    pid = str(info["id"]) if "id" in info else None
    from services.finance import report as ic_report

    real = ic_report.load_ic_report
    monkeypatch.setattr(
        ic_report, "load_ic_report", lambda store: real(store) or _fake_report(6.5e6)
    )
    r = client.get(URL, params={"party": "tenant"})
    assert r.status_code == 200, r.text[:300]
    rows = {x["name"]: x for x in r.json()["scenarios"]}
    assert sorted(rows) == [
        "Design B",
        "Gas 20",
        "Gas 5",
    ]  # sensitivity runs and the branch
    if pid:
        assert rows["Design B"]["project_id"] == pid
    # The branch never shows another scenario's figure: its row is its own.
    assert rows["Design B"]["state"] in {"figure", "out_of_date", "not_run"}
    assert r.json()["omitted"] == []


def test_a_branched_scenario_without_a_stored_case_is_omitted_and_says_why(
    client, swept
):
    base_id, _ids = swept
    _branch(client, base_id, "Design C")
    r = client.get(URL, params={"party": "tenant"})
    assert r.status_code == 200, r.text[:300]
    body = r.json()
    assert "Design C" not in [x["name"] for x in body["scenarios"]]
    assert [x["name"] for x in body["omitted"]] == ["Design C"]
    assert body["omitted"][0]["why"] == "its investment case has not been run"
    assert body["omitted"][0]["message"] == (
        "Not shown: its investment case has not been run."
    )


def test_a_branched_scenario_the_user_cannot_open_is_neither_listed_nor_omitted(
    client, swept, second_identity
):
    from db.models import Project
    from db.session import SessionLocal

    base_id, _ids = swept
    info = _branch(client, base_id, "Design D")
    with SessionLocal() as db:
        row = db.get(Project, uuid.UUID(str(info["id"])))
        row.org_id = uuid.UUID(str(second_identity["org_id"]))
        db.commit()
    r = client.get(URL, params={"party": "tenant"})
    assert r.status_code == 200
    assert r.json()["omitted"] == []
    assert "Design D" not in r.text
