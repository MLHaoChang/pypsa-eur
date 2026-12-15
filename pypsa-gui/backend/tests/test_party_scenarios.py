"""One party's NPV across the scenarios (site-commercial-ux 15, K5 slice 2): each row is read
from the scenario's stored report, and a scenario with no figure says why, never 0."""

from __future__ import annotations

from types import SimpleNamespace

from harness import sensitivity_comparison as sc
from services.results_workbook.party_scenarios import party_scenario_rows
from services.results_workbook.scenarios import Run, Scenarios


def _report(*rows):
    payload = {"party_npv": list(rows)}
    return SimpleNamespace(
        model_dump=lambda mode="json": {
            "sections": {"participants": {"payload": payload}}
        }
    )


def _run(name, *, reasons=(), report=None, stale=False):
    return Run(
        name=name,
        project_id=name + "-id",
        reasons=list(reasons),
        ic_report=report,
        case_state={"stale": stale} if report is not None else None,
    )


def test_rows_read_each_scenarios_own_report_and_say_why_when_there_is_no_figure():
    def tenant(npv, reason=None):
        return {"participant": "Tenant", "npv": npv, "reason": reason}

    scen = Scenarios(
        runs=[
            _run("a", report=_report(tenant(2_900_000.0))),
            _run("b", report=_report(tenant(-1_200.0))),
            _run("c", report=_report(tenant(None, "wacc_nominal_missing"))),
            _run("d", reasons=["case_unsolved"]),
            _run("e", reasons=["case_stale"]),
            _run("f", reasons=["mode_differs"]),
            _run("g"),
            _run(
                "h",
                report=_report(
                    tenant(5.0),
                ),
                stale=True,
            ),
            _run(
                "i",
                report=_report({"participant": "Landlord", "npv": 1.0, "reason": None}),
            ),
        ]
    )
    rows = {r["name"]: r for r in party_scenario_rows(scen, " tenant ")}
    assert (rows["a"]["state"], rows["a"]["npv"]) == ("figure", 2_900_000.0)
    assert rows["b"]["npv"] == -1_200.0
    assert (rows["c"]["state"], rows["c"]["npv"], rows["c"]["reason"]) == (
        "not_established",
        None,
        "wacc_nominal_missing",
    )
    assert rows["d"]["state"] == "not_run"
    assert (
        rows["e"]["state"] == "out_of_date"
        and rows["e"]["message"] == sc._REASONS["case_stale"]
    )
    assert (
        rows["f"]["state"] == "not_comparable"
        and rows["f"]["message"] == sc._REASONS["mode_differs"]
    )
    assert rows["g"]["state"] == "no_report"
    assert rows["h"]["state"] == "out_of_date" and rows["h"]["npv"] is None
    assert rows["i"]["state"] == "party_missing"


def test_no_scenarios_is_an_empty_list():
    assert party_scenario_rows(None, "Tenant") == []
    assert party_scenario_rows(Scenarios(runs=[]), "Tenant") == []


def test_every_experiment_reason_is_worded_and_a_non_finite_npv_says_why():
    from services.results_workbook.scenarios import EXPERIMENT_REASONS

    for reason, text in EXPERIMENT_REASONS.items():
        (row,) = party_scenario_rows(
            Scenarios(runs=[_run("x", reasons=[reason])]), "Tenant"
        )
        assert row["state"] == "not_comparable" and row["message"] == text
    bad = _report({"participant": "Tenant", "npv": float("nan"), "reason": None})
    (row,) = party_scenario_rows(Scenarios(runs=[_run("n", report=bad)]), "Tenant")
    assert (row["state"], row["npv"], row["reason"]) == (
        "not_established",
        None,
        "party_npv_not_established",
    )
