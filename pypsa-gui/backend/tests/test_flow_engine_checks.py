# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""Engine findings use the same checks and sentences as their start paths."""

from types import SimpleNamespace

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


@pytest.mark.parametrize(
    ("strategy", "sclopf", "years"),
    [
        ("full", False, []),
        ("full", False, [2030]),
        ("full", False, [2030, 2040]),
        ("myopic", False, [2030, 2040]),
        ("rolling", False, []),
        ("full", True, []),
    ],
)
def test_island_returns_only_the_applicable_native_refusals(strategy, sclopf, years):
    reason = island.strategy_refusal(solve_strategy=strategy, sclopf=sclopf)
    messages = ([island.multi_period_reason(years)] if years else []) + (
        [reason] if reason else []
    )
    items = checks.island_items(solve_strategy=strategy, sclopf=sclopf, years=years)
    assert [x["message"] for x in items] == messages
    assert all(x["severity"] == "error" and x["blocking"] for x in items)
    assert all(x["run_kind"] == "control_checks" for x in items)


def test_engine_entries_use_their_adapters():
    assert checks.ENGINES == (
        ("integrated_design", checks.design_check_items),
        ("sizing_loop", checks.sizing_loop_items),
        ("control_checks", checks.island_items),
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
