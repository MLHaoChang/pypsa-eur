"""The get_party_scenarios chat tool (site-commercial-ux 15b): the route's rows, states and 409, never a 0."""

from __future__ import annotations

import pytest
from fastapi import HTTPException

from services.chat_dispatchers import party_scenarios as D


def test_the_tool_is_registered_read_only_with_the_route():
    from harness.catalogue import TOOL_ROUTES, safety_tier_for

    assert "get_party_scenarios" in D.DISPATCHERS
    assert TOOL_ROUTES["get_party_scenarios"] == [
        ("GET", "/api/results/party-scenarios")
    ]
    assert safety_tier_for("get_party_scenarios") == "read"


def test_rows_are_the_routes_own_with_party_passed(monkeypatch):
    import routers.party_scenarios as R

    rows = {
        "scenarios": [
            {
                "name": "a",
                "project_id": "1",
                "state": "figure",
                "npv": 12.5,
                "reason": None,
                "message": None,
            },
            {
                "name": "b",
                "project_id": "2",
                "state": "no_report",
                "npv": None,
                "reason": None,
                "message": "it has no investment case yet",
            },
            {
                "name": "c",
                "project_id": "3",
                "state": "party_missing",
                "npv": None,
                "reason": None,
                "message": "it does not have this party",
            },
        ]
    }
    seen = {}

    def fake(party, user=None):
        seen["party"] = party
        return rows

    monkeypatch.setattr(R, "get_party_scenarios", fake)
    out = D.get_party_scenarios("tenant")
    assert seen["party"] == "tenant" and out == rows
    assert all(r["npv"] is None for r in out["scenarios"] if r["state"] != "figure")


def test_a_running_solve_is_the_routes_409(monkeypatch):
    import routers.party_scenarios as R

    def fake(party, user=None):
        raise HTTPException(
            409,
            {"error_kind": "results_workbook_stale", "message": "A solve is running"},
        )

    monkeypatch.setattr(R, "get_party_scenarios", fake)
    with pytest.raises(HTTPException) as e:
        D.get_party_scenarios("tenant")
    assert (
        e.value.status_code == 409
        and e.value.detail["error_kind"] == "results_workbook_stale"
    )


def _run(name, reasons=(), report=None, case_state=None):
    from types import SimpleNamespace

    return SimpleNamespace(
        name=name,
        project_id=name,
        reasons=list(reasons),
        ic_report=report,
        case_state=case_state,
    )


def test_every_state_but_figure_carries_a_message_never_a_zero():
    from services.results_workbook import party_scenarios as P

    def payload(rows):
        sections = {"participants": {"payload": {"party_npv": rows}}}
        return type(
            "R", (), {"model_dump": lambda self, mode=None: {"sections": sections}}
        )()

    def report(npv, reason=None):
        return payload([{"participant": "tenant", "npv": npv, "reason": reason}])

    runs = [
        _run("fig", report=report(5.0)),
        _run("unsolved", reasons=["case_unsolved"]),
        _run("nope", report=report(None, "wacc_nominal_missing")),
        _run("nocase"),
        _run("other", report=report(1.0)),
    ]
    runs[3].ic_report = None
    runs[4].ic_report = payload([{"participant": "x", "npv": 1.0}])
    scen = type("S", (), {"runs": runs})()
    rows = {r["name"]: r for r in P.party_scenario_rows(scen, "tenant")}
    assert rows["fig"]["state"] == "figure" and rows["fig"]["npv"] == 5.0
    assert (
        rows["unsolved"]["state"] == "not_run"
        and rows["unsolved"]["message"] == "Not run yet."
    )
    assert rows["nope"]["state"] == "not_established"
    assert rows["nope"]["reason"] == "wacc_nominal_missing"
    assert rows["nope"]["message"] == "Not established: the WACC is not set."
    assert rows["nocase"]["state"] == "no_report" and rows["nocase"]["message"]
    assert rows["other"]["state"] == "party_missing" and rows["other"]["message"]
    for r in rows.values():
        if r["state"] != "figure":
            assert r["npv"] is None and r["message"]
