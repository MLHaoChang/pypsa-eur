"""No reader of a stored solve calls it current once a corrected solve rule reaches the project (`solve_is_current`)."""

# ruff: noqa: F811 -- imported shared fixtures.
import pytest
from fastapi import HTTPException

from harness import branch_calculations, calculations, navigation_join
from routers import operational_gap
from services import (
    assistant_tools,
    energy_flows_read,
    load_shape_read,
    loadflow_summary,
    retained_results,
    run_evidence,
    workflow_tools,
)
from services.results import headline_kpis
from services.solver import solve_rules
from tests.test_branch_loading_assurance import grid, solve  # noqa: F401
from tests.test_navigation_join import evidence, opened, private_store  # noqa: F401
from tests.test_workflow_tools import baseline  # noqa: F401


@pytest.fixture
def ctx(grid):
    return solve(grid)


def _branch(ctx, _monkeypatch):
    return branch_calculations.source(ctx, "L12", False, "Line")["valid_solve"]


def _checked(ctx, _monkeypatch):
    return calculations.solve_matches_inputs(ctx)


def _loadflow(_ctx, _monkeypatch):
    return "Re-solve" not in str(loadflow_summary.get_loadflow_summary())


def _gap(_ctx, _monkeypatch):
    return operational_gap._live_fingerprint() is not None


def _run(ctx, monkeypatch):
    recorded = ctx.network.meta["assistant_solve_input_fingerprint"]
    record = {"status": "completed", "fingerprint": recorded, "run_id": "r"}
    monkeypatch.setattr(run_evidence, "get_run_evidence", lambda _id: record)
    monkeypatch.setattr(
        run_evidence, "list_project_runs", lambda **_kw: {"items": [record]}
    )
    monkeypatch.setattr(retained_results, "run_ref", lambda *_a, **_kw: {})
    return retained_results.run_binding("r")[1]["run_is_current"]


def _energy(_ctx, _monkeypatch):
    return energy_flows_read._inputs_changed() is False


def _shape(_ctx, _monkeypatch):
    return load_shape_read._inputs_changed() is False


def _chart(_ctx, _monkeypatch):
    """The chat's chart of a result; its refusal names the rule and not an input."""
    try:
        assistant_tools.create_chart("Line", "p0", ["L12"], "result")
    except HTTPException as exc:
        assert "more accurately" in str(exc.detail)
        return False
    return True


@pytest.mark.parametrize(
    "says_current", [_branch, _checked, _loadflow, _gap, _run, _energy, _shape, _chart]
)
def test_a_corrected_rule_makes_every_reader_say_not_current(
    client, ctx, monkeypatch, says_current
):
    assert says_current(ctx, monkeypatch) is True
    monkeypatch.setattr(solve_rules, "RULES", {"new": (1, lambda _n, _cfg: True)})
    assert says_current(ctx, monkeypatch) is False
    workflow_tools._record_solve_inputs(ctx.network, ctx.solver_state["solver_config"])
    assert says_current(ctx, monkeypatch) is True


def test_a_chart_of_the_stored_solve_no_longer_shows_the_checked_figure(
    client, ctx, monkeypatch
):
    scope, record = evidence(ctx)
    action = opened(client, ctx)
    assert (
        navigation_join.join(ctx, action, scope, record)["shows"] == "checked_evidence"
    )
    monkeypatch.setattr(solve_rules, "RULES", {"new": (1, lambda _n, _cfg: True)})
    assert navigation_join.join(ctx, action, scope, record) == {
        "shows": "different_view",
        "reason": "inputs_changed",
    }


def test_the_headline_gives_the_true_cause(client, ctx, monkeypatch):
    monkeypatch.setattr(solve_rules, "RULES", {"new": (1, lambda _n, _cfg: True)})
    assert headline_kpis._unverified(ctx) == (
        "stale",
        "The app now solves this project more accurately. Run it again.",
    )


def test_a_solve_that_recorded_no_inputs_is_neither_current_nor_not(ctx):
    ctx.network.meta.pop("assistant_solve_input_fingerprint")
    assert workflow_tools.solve_is_current(ctx) is None
