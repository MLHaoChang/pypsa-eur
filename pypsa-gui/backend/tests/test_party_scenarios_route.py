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
