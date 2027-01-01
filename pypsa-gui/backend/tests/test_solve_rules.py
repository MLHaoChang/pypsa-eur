"""A stored plan reads out of date when a solve rule reaches its project and the solve did not record it."""

import copy
import dataclasses
import types

import pypsa
import pytest

from services import run_gates, workflow_tools
from services.provenance_graph import runs
from services.solver import solve_rules as R
from tests.test_project_flow import _flow, _kinds, _put, _wait_idle, site  # noqa: F401


@pytest.fixture
def rule(monkeypatch):
    """One rule at version 1 that reaches a network with a battery."""
    monkeypatch.setattr(
        R, "RULES", {"battery": (1, lambda n, cfg: len(n.storage_units) > 0)}
    )


def _net(battery=True):
    n = pypsa.Network()
    n.add("Bus", "b")
    if battery:
        n.add("StorageUnit", "s", bus="b", p_nom=1.0)
    return n


def test_only_a_reached_project_without_the_record_is_outdated(rule, monkeypatch):
    old, plain, new = _net(), _net(battery=False), _net()
    R.record(new, None)
    assert new.meta[R.META_KEY] == {"battery": 1}
    assert R.outdated(old, None) == ("battery",)
    assert R.outdated(plain, None) == () and R.outdated(new, None) == ()
    monkeypatch.setitem(R.RULES, "battery", (2, R.RULES["battery"][1]))
    assert R.outdated(new, None) == ("battery",)


def test_without_a_rule_no_stored_plan_is_outdated(monkeypatch):
    """An old solve (no record) and one from another version (a rule since removed) both stay current."""
    monkeypatch.setattr(R, "RULES", {})
    old, other = _net(), _net()
    other.meta[R.META_KEY] = {"gone": 3}
    assert R.outdated(old, None) == () and R.outdated(other, None) == ()


def test_a_rule_that_cannot_be_read_counts_as_reaching(monkeypatch):
    monkeypatch.setattr(R, "RULES", {"broken": (1, lambda n, cfg: n.nothing_here)})
    n = _net()
    assert R.outdated(n, None) == ("broken",)
    R.record(n, None)
    assert R.outdated(n, None) == ()


def test_the_record_survives_a_save(rule, tmp_path):
    n = _net()
    R.record(n, None)
    n.export_to_netcdf(tmp_path / "n.nc")
    assert R.outdated(pypsa.Network(tmp_path / "n.nc"), None) == ()


def test_the_optimisation_verdict_and_the_figures_guard_follow_the_record(
    client, session_ctx, monkeypatch
):
    from harness.calculations import solve_matches_inputs

    assert (
        client.post(
            "/api/projects/from_template/eh_microgrid", params={"name": "m"}
        ).status_code
        == 200
    )
    ctx = session_ctx(client)
    n, cfg = ctx.network, ctx.solver_state["solver_config"]
    # In the project, as a solve does: with the island limits on, the record holds the project's island settings.
    run_gates._on(ctx, lambda: workflow_tools._record_solve_inputs(n, cfg))
    ctx.solver_state.update(status="completed", condition="optimal")

    def state():
        read = runs.read(ctx)
        read = types.SimpleNamespace(**{**vars(read), "dispatch": "fresh"})
        return runs.results_verdicts(read)["optimisation"].state

    assert state() == "fresh" and solve_matches_inputs(ctx)
    before = copy.deepcopy(n.meta)
    monkeypatch.setattr(
        R, "RULES", {"battery": (1, lambda net, _cfg: len(net.storage_units) > 0)}
    )
    assert state() == "stale" and not solve_matches_inputs(ctx)
    solved = dataclasses.replace(runs.read(ctx), dispatch="fresh")
    for current, only in ((solved.current, True), (("edited", None), False)):
        read = dataclasses.replace(solved, current=current)
        monkeypatch.setattr(runs, "read_runs", lambda _ctx=None, read=read: read)
        assert runs.only_rules_changed(ctx) is only
    assert {k: v for k, v in n.meta.items() if k != R.META_KEY} == {
        k: v for k, v in before.items() if k != R.META_KEY
    }
    run_gates._on(ctx, lambda: workflow_tools._record_solve_inputs(n, cfg))
    assert state() == "fresh" and solve_matches_inputs(ctx)


def test_the_flow_says_whether_a_rule_alone_made_the_run_out_of_date(
    client,
    site,  # noqa: F811
    monkeypatch,
):
    from tests.test_pg13_edit_keeps_run import _all_components_network

    project = site(_all_components_network(), name="rule_only")
    assert client.post("/api/simulation/run").status_code == 200
    assert _wait_idle(client)["status"] == "completed"

    def rules_only():
        body = _flow(client, project)
        row = next(s for s in body["sections"] if s["section"] == "results")
        return _kinds(body)["optimisation"], row.get("only_rules_changed")

    assert rules_only() == ("fresh", None)
    monkeypatch.setattr(
        R, "RULES", {"battery": (1, lambda n, _cfg: len(n.storage_units) > 0)}
    )
    runs._cache.clear()  # held per edit; a new app version starts with none
    assert rules_only() == ("stale", True)
    # The figures stay on screen, and no reader's header says why: the flow does.
    r = client.get("/api/results/generators")
    assert r.status_code == 200 and "x-results-state" not in r.headers
    # An edit is a cause of its own.
    _put(client, "generators", "g", marginal_cost=25.0)
    assert rules_only() == ("stale", None)


def test_no_merge_drops_a_rule():
    """Several branches add a line to the table. A new rule adds its name here."""
    assert list(R.RULES) == [
        "budget_single_period",
        "budget_counts_additions",
        "demand_charge_full_year",
        "limits_per_period",
        "power_flow_with_stages",
        "n1_with_stages",
        "whole_numbers_without_presolve",
        "modules_with_limits_highs_1_16",
        "ramp_start_stop",
        "module_units",
        "candidate_start",
        "state_over_windows",
        "ramp_limit_on_its_own_asset",
        "always_on_before_a_window",
        "clean_energy_converter",
        "co2_hourly_efficiency",
        "constant_load_growth",
        "schedule_on_sized_link",
        "electric_by_bus",
        "bus_named_like_a_load",
        "converter_period_weights",
        "build_years",
        "earlier_results_stay_whole",
        "unit_loss_cover",
        "reserve_buses",
        "module_response",
        "stopped_solve_needs_a_valid_plan",
        "calendar_step_weights",
        "battery_wear",
        "shut_branch_opens_its_ring",
        "electric_rings_split_by_reactance",
        "sized_line_gets_its_impedance",
        "typed_transformer_impedance",
        "line_losses_leave_the_rating",
        "margin_counts_reach",
        "margin_branch_limits",
        "margin_rings",
        "island_serves_over_its_own_network",
        "margin_battery_control",
        "hourly_removal_unpaid",
        "smoothing_per_period",
        "fixed_sizes_hold_reserves",
        "settled_frequency",
    ]
