# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""Engine findings use the same checks and sentences as their start paths."""

from types import SimpleNamespace

import pandas as pd
import pypsa
import pytest

from services import flow_engine_checks as checks
from services import flow_sections, flow_service, solve_queue
from services.adequacy import sizing_loop_runner
from services.integrated_design import job, run
from services.pypsa_service import PyPSAService
from services.solver import island


def test_design_reasons_keep_order_text_location_and_blocking():
    source = {
        "ready": False,
        "reasons": [
            {
                "input": "Grid connection",
                "why": "Connect the site to the grid.",
                "where": {"id": "connection", "name": "Connection & grid"},
                "blocks": True,
            },
            {
                "input": "Outages of feeders",
                "why": "No feeder failures could be included.",
                "where": None,
                "blocks": False,
            },
        ],
        "more": 2,
    }

    blocker, advisory, more = checks.design_items(source)
    assert blocker["code"] == "integrated_design_grid_connection"
    assert advisory["code"] == "integrated_design_outages_of_feeders"
    assert blocker["target"]["where"] == source["reasons"][0]["where"]
    assert blocker["target"]["field"] == "connection"
    assert advisory["target"]["field"] is None
    assert advisory["target"].get("where") is None
    assert [x["message"] for x in (blocker, advisory)] == [
        x["why"] for x in source["reasons"]
    ]
    assert [(x["blocking"], x["severity"]) for x in (blocker, advisory, more)] == [
        (True, "error"),
        (False, "warning"),
        (False, "warning"),
    ]
    assert more["code"] == "integrated_design_more"
    assert more["message"] == "And 2 more."
    assert {x["source"] for x in (blocker, advisory, more)} == {"integrated_design"}
    assert {x["run_kind"] for x in (blocker, advisory, more)} == {"integrated_design"}


def test_truncation_cannot_hide_the_only_blocking_reason():
    source = {
        "ready": False,
        "reasons": [
            {
                "input": "Feeder",
                "why": "Feeder details are unavailable.",
                "where": None,
                "blocks": False,
            }
        ],
        "more": 1,
    }
    advisory, more = checks.design_items(source)
    assert advisory["blocking"] is False
    assert more["blocking"] is True
    assert more["severity"] == "error"


def test_no_reasons_or_overflow_means_no_findings():
    assert checks.design_items({"ready": True, "reasons": [], "more": 0}) == []


def test_unsaved_design_matches_start_refusal(monkeypatch, tmp_path):
    from services.study_chain import feedback_run

    monkeypatch.setattr(run, "missing", lambda *_: (object(), []))
    monkeypatch.setattr(feedback_run, "_fingerprint", lambda _: ("saved", None))
    monkeypatch.setattr(
        feedback_run,
        "_probe",
        lambda *_: SimpleNamespace(fingerprint="live", matching=lambda _: "live"),
    )
    monkeypatch.setattr(run.study_chain, "_resident", lambda *_: None)
    with pytest.raises(run.StartError) as exc:
        run.start(
            SimpleNamespace(name="Example"), project_dir=tmp_path, project_key="unsaved"
        )
    assert exc.value.kind == run.UNSAVED
    (finding,) = checks.design_check_items(
        "Example", project_dir=tmp_path, project_key="unsaved"
    )
    assert finding["message"] == str(exc.value)
    assert finding["blocking"]


def test_unknown_saved_state_is_advisory_if_other_checks_do_not_block():
    (finding,) = checks.design_items(
        {"ready": True, "saved": None, "reasons": [], "more": 0}
    )
    assert finding["message"] == "Could not check whether the project is saved."
    assert not finding["blocking"]


def test_an_existing_section_mapping_wins_and_items_use_the_flow_builder(monkeypatch):
    monkeypatch.setitem(
        flow_sections.CODE_SECTION, "integrated_design_solver_settings", "scenarios"
    )
    source = {
        "reasons": [
            {
                "input": " Solver settings! ",
                "why": "Choose a solver.",
                "where": None,
                "blocks": True,
            },
        ],
        "more": 0,
    }
    (item,) = checks.design_items(source)
    assert item == {
        **flow_service._item(
            "integrated_design_solver_settings",
            "error",
            "Choose a solver.",
            "integrated_design",
            "scenarios",
            blocking=True,
        ),
        "run_kind": "integrated_design",
    }


@pytest.mark.parametrize("kind", [run.BUSY, run.REFUSED])
def test_check_start_error_is_an_explicit_warning(monkeypatch, tmp_path, kind):
    calls = []

    def unavailable(name, *, project_dir, project_key):
        calls.append((name, project_dir, project_key))
        raise run.StartError(kind, "Example check temporarily unavailable.")

    monkeypatch.setattr(run, "can_run", unavailable)
    (finding,) = checks.design_check_items(
        "Example", project_dir=tmp_path, project_key="example-key"
    )
    assert calls == [("Example", tmp_path, "example-key")]
    assert finding["code"] == "integrated_design_not_checked"
    assert finding["severity"] == "warning"
    assert not finding["blocking"]
    assert finding["message"].startswith("Could not check")
    assert "Example check temporarily unavailable." in finding["message"]
    assert finding["run_kind"] == "integrated_design"
    assert finding["target"]["section"] == "readiness"


def test_sizing_checks_and_basis_are_native_text_and_engine_specific():
    config = SimpleNamespace(
        solve_strategy="myopic",
        fixed_sizes="on",
        sclopf=True,
        lf_time_base="monthly_linked",
    )
    blockers = sizing_loop_runner.refusals(config)
    advisories = sizing_loop_runner.basis_lines(config)
    assert blockers and advisories
    items = checks.sizing_loop_items(config)
    assert [x["message"] for x in items] == blockers + advisories
    assert [x["code"] for x in items] == (
        ["sizing_loop_refusal"] * len(blockers)
        + ["sizing_loop_basis"] * len(advisories)
    )
    assert [(x["severity"], x["blocking"]) for x in items] == (
        [("error", True)] * len(blockers) + [("warning", False)] * len(advisories)
    )
    assert (
        {x["run_kind"] for x in items}
        == {x["source"] for x in items}
        == {"sizing_loop"}
    )
    assert {x["target"]["section"] for x in items} == {"readiness"}


def test_sizing_basis_receives_supplied_network_by_identity(monkeypatch):
    network = object()
    config = SimpleNamespace()

    def basis(actual_config, actual_network):
        assert actual_config is config
        assert actual_network is network
        return ["Example network basis."]

    monkeypatch.setattr(sizing_loop_runner, "basis_lines", basis)
    (finding,) = checks.sizing_loop_items(config, network)
    assert finding["message"] == "Example network basis."


def test_sizing_stages_keep_the_native_comparison_refusal():
    network = pypsa.Network()
    network.set_snapshots(pd.MultiIndex.from_tuples([(2030, 0), (2040, 0)]))
    config = SimpleNamespace()
    with pytest.raises(sizing_loop_runner.SizingLoopRefusal) as exc:
        sizing_loop_runner.reduce_year(network, config)
    (finding,) = [
        item for item in checks.sizing_loop_items(config, network) if item["blocking"]
    ]
    assert finding["message"] == str(exc.value)
    assert finding["run_kind"] == "sizing_loop"


@pytest.mark.parametrize("years", [[], [2030], [2030, 2040]])
def test_island_study_only_refuses_staged_networks(years):
    items = checks.island_items(years=iter(years))
    assert [x["message"] for x in items] == (
        [island.multi_period_reason(years)] if years else []
    )
    assert all(x["severity"] == "error" and x["blocking"] for x in items)
    assert all(x["run_kind"] == "control_checks" for x in items)


@pytest.mark.parametrize(
    ("mode", "enabled", "staged", "sclopf", "branch", "refuses"),
    [
        ("lopf", False, False, False, False, False),
        ("pf", True, False, False, False, False),
        ("lopf", True, False, False, False, True),
        ("lopf", True, True, False, False, False),
        ("lopf", True, True, True, False, False),
        ("lopf", True, True, True, True, True),
    ],
)
def test_island_constraints_use_the_effective_optimisation_path(
    monkeypatch,
    mode,
    enabled,
    staged,
    sclopf,
    branch,
    refuses,
):
    from services.solver import assumptions

    monkeypatch.setattr(
        assumptions, "resolve_branch_outages", lambda *_: ["line"] if branch else []
    )
    config = SimpleNamespace(
        mode=mode,
        island_constraints=enabled,
        solve_strategy="rolling",
        sclopf=sclopf,
        multi_investment_periods=staged,
    )
    network = SimpleNamespace(meta={})
    items = checks.island_optimisation_items(network, config)
    if refuses:
        with pytest.raises(island.IslandRefusal) as exc:
            island._wrap_with_island(network, None, config, island=None)
        (finding,) = items
        assert finding["message"] == str(exc.value)
        assert finding["run_kind"] == "optimisation"
        assert finding["code"] == "island_constraints_strategy_unsupported"
        assert finding["blocking"]
    else:
        assert items == []


def test_engine_entries_use_their_adapters():
    assert checks.ENGINES == (
        ("integrated_design", checks.design_check_items),
        ("sizing_loop", checks.sizing_loop_items),
        ("control_checks", checks.island_items),
        ("optimisation", checks.island_optimisation_items),
    )


def test_saved_project_is_checked_after_it_is_closed(
    api_project, project_storage_dir, registry_key_for, monkeypatch
):
    # Shared api_project fixture used by test_integrated_design_start_check.py.
    name = api_project("engine-check-closed")
    folder, key = project_storage_dir(name), registry_key_for(name)
    PyPSAService.drop(key)
    assert PyPSAService.get_context(key) is None

    def no_design_run(*_args, **_kwargs):
        pytest.fail("A pre-run check must not execute or queue a design")

    monkeypatch.setattr(job, "execute", no_design_run)
    queue_before = solve_queue.solve_queue.list_jobs()
    before = {
        p.relative_to(folder): p.read_bytes() for p in folder.rglob("*") if p.is_file()
    }
    expected = run.can_run(name, project_dir=folder, project_key=key)
    assert expected["saved"] is True
    assert expected["reasons"]
    items = checks.design_check_items(name, project_dir=folder, project_key=key)
    assert [x["message"] for x in items] == [r["why"] for r in expected["reasons"]]
    assert any(x["blocking"] for x in items)
    assert PyPSAService.get_context(key) is None
    assert solve_queue.solve_queue.list_jobs() == queue_before
    assert {
        p.relative_to(folder): p.read_bytes() for p in folder.rglob("*") if p.is_file()
    } == before
