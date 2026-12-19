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


@pytest.fixture
def stored_case(monkeypatch):
    """Every saved project without a report of its own holds a current one (tenant NPV 6.5 m)."""
    from services.finance import investment_case_runner as runner
    from services.finance import report as ic_report

    real = ic_report.load_ic_report
    monkeypatch.setattr(
        ic_report, "load_ic_report", lambda store: real(store) or _fake_report(6.5e6)
    )
    monkeypatch.setattr(runner, "staleness", lambda *a, **k: {"stale": False})
    monkeypatch.setattr(runner, "after_stale_run", lambda state, ctx: state)


@pytest.fixture
def no_stored_case(monkeypatch):
    from services.finance import report as ic_report

    monkeypatch.setattr(ic_report, "load_ic_report", lambda store: None)


def _patch_read(monkeypatch, by_name):
    """`sc._read` as is, except for the named branches: `by_name[name](read_or_None)`."""
    from harness import sensitivity_comparison as sc

    real = sc._read

    def read(project):
        hook = by_name.get(project.name)
        if hook is None:
            return real(project)
        return hook(real, project)

    monkeypatch.setattr(sc, "_read", read)


def _get(client):
    r = client.get(URL, params={"party": "tenant"})
    assert r.status_code == 200, r.text[:300]
    return r.json()


def test_a_current_branch_with_a_stored_case_lists_its_own_figure(
    client, swept, stored_case
):
    base_id, _ids = swept
    info = _branch(client, base_id, "Design B")
    body = _get(client)
    rows = {x["name"]: x for x in body["scenarios"]}
    assert "Design B" in rows
    assert rows["Design B"]["project_id"] == str(info["id"])
    assert rows["Design B"]["state"] == "figure"
    assert rows["Design B"]["npv"] == 6.5e6
    assert body["omitted"] == [] and body["not_read"] == 0


def test_a_stale_branch_lists_as_out_of_date_beside_a_current_one(
    client, swept, stored_case, monkeypatch
):
    base_id, _ids = swept
    _branch(client, base_id, "Design A")
    _branch(client, base_id, "Design S")

    def stale(real, project):
        read = real(project)
        read["fresh"] = False
        return read

    _patch_read(monkeypatch, {"Design S": stale})
    rows = {x["name"]: x for x in _get(client)["scenarios"]}
    assert rows["Design A"]["state"] == "figure"
    assert rows["Design S"]["state"] == "out_of_date"


def test_a_stale_branch_with_no_stored_case_is_omitted_not_listed(
    client, swept, no_stored_case, monkeypatch
):
    base_id, _ids = swept
    _branch(client, base_id, "Design S")

    def stale(real, project):
        read = real(project)
        read["fresh"] = False
        return read

    _patch_read(monkeypatch, {"Design S": stale})
    body = _get(client)
    assert "Design S" not in [x["name"] for x in body["scenarios"]]
    assert [(x["name"], x["why"], x["message"]) for x in body["omitted"]] == [
        (
            "Design S",
            "its investment case has not been run",
            "Not shown: its investment case has not been run.",
        )
    ]


def test_a_branch_without_a_stored_case_is_omitted_with_the_exact_sentence(
    client, swept, no_stored_case
):
    base_id, _ids = swept
    _branch(client, base_id, "Design C")
    body = _get(client)
    assert "Design C" not in [x["name"] for x in body["scenarios"]]
    assert [(x["name"], x["why"], x["message"]) for x in body["omitted"]] == [
        (
            "Design C",
            "its investment case has not been run",
            "Not shown: its investment case has not been run.",
        )
    ]


@pytest.mark.parametrize(
    "exc",
    [
        OSError("/secret/path/ctx.nc is gone"),
        ValueError("secret-detail"),
        __import__("fastapi").HTTPException(404, "secret-detail"),
    ],
    ids=["oserror", "valueerror", "http404"],
)
def test_one_broken_branch_is_omitted_and_never_fails_the_others(
    client, swept, stored_case, monkeypatch, exc
):
    base_id, ids = swept
    _branch(client, base_id, "Design A")
    _branch(client, base_id, "Design Z")

    def boom(real, project):
        raise exc

    _patch_read(monkeypatch, {"Design Z": boom})
    r = client.get(URL, params={"party": "tenant"})
    assert r.status_code == 200, r.text[:300]
    body = r.json()
    names = [x["name"] for x in body["scenarios"]]
    assert "Design A" in names and "Design Z" not in names
    assert sorted(x for x in names if x.startswith("Gas")) == ["Gas 20", "Gas 5"]
    assert [(x["name"], x["why"], x["message"]) for x in body["omitted"]] == [
        (
            "Design Z",
            "its saved project could not be read",
            "Not shown: its saved project could not be read.",
        )
    ]
    assert "secret" not in r.text and "ctx.nc" not in r.text


def test_an_experiment_case_child_is_neither_listed_nor_omitted(
    client, swept, no_stored_case
):
    base_id, _ids = swept
    _branch(client, base_id, "exp-" + "0" * 32 + "-case")
    body = _get(client)
    assert body["omitted"] == []
    assert all(not x["name"].startswith("exp-") for x in body["scenarios"])


def test_an_inaccessible_branch_is_absent_beside_a_readable_one(
    client, swept, stored_case, second_identity
):
    from db.models import Project
    from db.session import SessionLocal

    base_id, _ids = swept
    _branch(client, base_id, "Design A")
    hidden = _branch(client, base_id, "Design D")
    with SessionLocal() as db:
        row = db.get(Project, uuid.UUID(str(hidden["id"])))
        row.org_id = uuid.UUID(str(second_identity["org_id"]))
        db.commit()
    r = client.get(URL, params={"party": "tenant"})
    assert r.status_code == 200
    body = r.json()
    assert "Design A" in [x["name"] for x in body["scenarios"]]
    assert body["omitted"] == []
    assert "Design D" not in r.text and str(hidden["id"]) not in r.text


def test_branches_past_the_cap_are_counted_not_read(
    client, swept, no_stored_case, monkeypatch
):
    from harness import sensitivity_comparison as sc

    base_id, _ids = swept
    for name in ("Design 1", "Design 2", "Design 3"):
        _branch(client, base_id, name)
    monkeypatch.setattr(sc, "MAX_CASES", 2)
    body = _get(client)
    assert [x["name"] for x in body["omitted"]] == ["Design 1", "Design 2"]
    assert body["not_read"] == 1 and body["read_cap"] == 2
    # The chat tool carries the route's payload, cap and totals included.
    from services.chat_dispatchers import party_scenarios as D

    chat = D.get_party_scenarios("tenant")
    assert chat["not_read"] == 1 and len(chat["omitted"]) == 2


def test_a_malformed_case_file_omits_that_branch_and_never_raises(
    client, swept, stored_case
):
    """Direct on `gather_branched` (the route case is below)."""
    from pathlib import Path

    from routers.results import _workbook_readers
    from services import project_registry
    from services.results_workbook.party_scenarios import gather_branched
    from services.workflow_tools import SENSITIVITY_CASE_FILE

    base_id, _ids = swept
    _branch(client, base_id, "Design A")
    bad = _branch(client, base_id, "Design M")
    with chat_tools._acting() as (db, user):
        row = project_registry.resolve_project(db, user, str(bad["id"]))
        Path(project_registry.project_dir(row), SENSITIVITY_CASE_FILE).write_text("[1]")
    runs, omitted, not_read = gather_branched(base_id, **_workbook_readers())
    assert [r.name for r in runs] == ["Design A"]
    assert [(x["name"], x["why"], x["message"]) for x in omitted] == [
        (
            "Design M",
            "its saved project could not be read",
            "Not shown: its saved project could not be read.",
        )
    ]
    assert not_read == 0


def test_a_sensitivity_child_holding_a_non_object_case_file_never_409s_the_route(
    client, swept
):
    """15e: `[1]` in one child's `sensitivity_case.json` counts that child as unreadable (named in
    `omitted`) and the other scenarios still list."""
    from pathlib import Path

    from services import project_registry
    from services.workflow_tools import SENSITIVITY_CASE_FILE

    _base_id, ids = swept
    with chat_tools._acting() as (db, user):
        row = project_registry.resolve_project(db, user, ids["Gas 5"])
        Path(project_registry.project_dir(row), SENSITIVITY_CASE_FILE).write_text("[1]")
    body = _get(client)
    assert [x["name"] for x in body["scenarios"]] == ["Gas 20"]
    assert [x["name"] for x in body["omitted"]] == ["Gas 5"]
