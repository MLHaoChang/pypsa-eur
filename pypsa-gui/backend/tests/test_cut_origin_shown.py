# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""E8-35: every place that shows a solve's cost or sizes says when they rest on old frequency cuts."""

from __future__ import annotations

import io
import json
import pathlib
import queue
import re

import openpyxl
import pypsa
import pytest

from services.pypsa_service import PyPSAService
from services.solver import cut_origin as co
from services.solver import island as isl
from services.solver.diagnostics import _diagnose_infeasibility, take_constraint_hints
from services.solver_service import SolverConfig
from tests.test_compare_eh_study import _child
from tests.test_pg13_edit_keeps_run import _solved_site
from tests.test_project_flow import _flow, site  # noqa: F401
from tests.test_solve_rules_stored_results import solved  # noqa: F401
from tests.test_template_marker import baseline, eh_base  # noqa: F401

OLD = {
    "version": co.VERSION,
    "state": co.EARLIER_SITE,
    "changed": ["project"],
    "applied": 3,
    "not_applied": 0,
}
SAID = co.sentence(OLD)


def test_the_flow_carries_the_sentence_to_the_results_pages(client, site, session_ctx):  # noqa: F811
    project = _solved_site(client, site, "cuts_flow")

    def notes():
        row = next(
            s for s in _flow(client, project)["sections"] if s["section"] == "results"
        )
        return row.get("frequency_cuts_notes")

    assert notes() is None
    session_ctx(client).network.meta[co.META_KEY] = OLD
    assert notes() == [SAID]


@pytest.mark.parametrize(
    "on, cuts, solve, said",
    [
        (True, 1, OLD, [SAID, co.STUDIES]),
        (False, 1, OLD, [SAID]),
        (True, 0, OLD, [SAID]),
        (True, 1, {**OLD, "state": co.THIS_SITE}, []),
    ],
)
def test_studies_are_named_beside_it_while_the_cuts_are_in_force(
    tmp_path, on, cuts, solve, said
):
    (tmp_path / isl.CUTS_FILE).write_text(
        '{"cuts": [%s]}'
        % (
            '{"period": 2030, "hour": 0, "scenario": "", "kind": "inertia", "required": 9.0}'
            if cuts
            else ""
        )
    )
    ctx = PyPSAService.build_context()
    ctx.network, ctx.storage_dir = pypsa.Network(), str(tmp_path)
    ctx.network.meta[co.META_KEY] = solve
    ctx.solver_state["solver_config"] = SolverConfig(island_constraints=on)
    assert co.results_notes(ctx) == said


DAMAGED = {
    "not UTF-8": b'{"cuts": [], "note": "\xff"}',
    "cuts a number": b'{"cuts": 5}',
    "cuts true": b'{"cuts": true}',
    "a cut a number": b'{"cuts": [5]}',
    "deep": b"[" * 200_000,
    "a long number": b'{"cuts": [{"required": ' + b"9" * 5000 + b"}]}",
}


@pytest.mark.parametrize("damage", DAMAGED)
def test_a_damaged_cuts_file_is_refused_by_name_and_breaks_no_page(
    client,  # noqa: F811
    solved,  # noqa: F811
    damage,
    monkeypatch,
):
    from services import study_solve

    monkeypatch.setattr(
        "services.dispatch_status.dispatch_status", lambda *a, **k: "fresh"
    )
    solved.solver_state["solver_config"].island_constraints = True
    assert client.post("/api/projects/Tool Baseline").status_code == 200
    folder = pathlib.Path(solved.storage_dir)
    (folder / isl.CUTS_FILE).write_bytes(DAMAGED[damage])
    with pytest.raises(isl.IslandRefusal, match="cannot be read.*Clear all cuts"):
        isl.read_cuts_file(folder)
    study = pypsa.Network()
    study.meta = {co.META_KEY: OLD}
    for held in (None, {"network": study}):
        monkeypatch.setattr(study_solve, "fallback", lambda _ctx=None, held=held: held)
        for page in ("flow", "results-summary"):
            res = client.get(f"/api/projects/Tool Baseline/{page}")
            assert res.status_code == 200, res.text
    assert "it is not known for which version" in co.note(solved)


def test_compare_carries_it_for_the_side_it_is_about(client, solved, monkeypatch):  # noqa: F811
    monkeypatch.setattr(
        "services.dispatch_status.dispatch_status", lambda *a, **k: "fresh"
    )
    assert client.post("/api/projects/Tool Baseline").status_code == 200
    _child(client)
    solved.network.meta[co.META_KEY] = OLD
    assert client.post("/api/projects/Tool Baseline").status_code == 200

    def said(name):
        res = client.get(f"/api/projects/{name}/results-summary")
        assert res.status_code == 200, res.text
        return res.json()["frequency_cuts_note"]

    assert (said("Tool Baseline"), said("Tool What If")) == (SAID, None)


def _about(blob, sheet="About"):
    return {
        r[0]: r[1]
        for r in openpyxl.load_workbook(io.BytesIO(blob))[sheet].iter_rows(
            values_only=True
        )
        if r[0]
    }


@pytest.mark.parametrize("note", [SAID, None])
def test_the_results_workbook_says_it_on_its_first_sheet(note):
    from services import results_workbook as RW
    from tests.test_results_workbook_views_grid import _rdf

    n = pypsa.Network()
    blob = RW.build_results_workbook(
        RW.WorkbookInputs(
            network=n,
            cfg=SolverConfig(),
            lost_load=None,
            result_df=_rdf,
            views=[],
            project="Base",
            solved_settings=lambda: None,
            freshness={"results_current": True, "frequency_cuts_note": note},
        )
    )
    assert _about(blob).get("Frequency cuts") == co.with_meaning(note)


@pytest.mark.parametrize("note", [SAID, None])
def test_the_investment_case_workbook_says_it(note, monkeypatch):
    from routers import results
    from tests.test_finance_export_xlsx import _report

    monkeypatch.setattr("services.finance.report.load_ic_report", lambda _: _report())
    monkeypatch.setattr(results, "get_investment_case", lambda: {"report": None})
    monkeypatch.setattr(co, "note", lambda ctx: note)
    blob = results.get_investment_case_export().body
    assert _about(blob).get("Frequency cuts") == co.with_meaning(note)


def test_the_report_discloses_it(solved):  # noqa: F811
    from services.reports import evidence as E
    from services.reports import network_chapters as N

    solved.network.meta[co.META_KEY] = OLD
    network = N._read_sources(solved, solved.network, None)
    assert (
        co.with_meaning(SAID)
        in E.collect_evidence(
            study_report=None, eh_report=None, worksheet=None, network=network
        ).required_disclosures
    )


@pytest.mark.parametrize(
    "used, said",
    [
        (
            {"given": 3, "not_applied": 1},
            "2 frequency cuts of an earlier search were in force. If the site changed since then, they can be",
        ),
        ({"given": 1, "not_applied": 1}, None),
        (None, None),
    ],
)
def test_a_solve_without_a_plan_names_the_cuts_as_a_possible_cause(used, said):
    n = pypsa.Network()
    setattr(n, isl.CUTS_USED_ATTR, used)
    log: queue.SimpleQueue = queue.SimpleQueue()
    take_constraint_hints()
    _diagnose_infeasibility(n, SolverConfig(island_constraints=True), log)
    text = " ".join(log.get() for _ in range(log.qsize()))
    hints = [h["text"] for h in take_constraint_hints() if h["constraint"] == co.LABEL]
    if said is None:
        assert "earlier search" not in text and hints == []
    else:
        assert said in text and "clear the cuts in Grid study > Frequency cuts" in text
        assert len(hints) == 1 and hints[0].startswith(said)


def test_cuts_of_an_earlier_solve_are_no_cause_once_the_rows_are_off():
    n = pypsa.Network()
    setattr(n, isl.CUTS_USED_ATTR, {"given": 3, "not_applied": 0})
    assert co.infeasible_line(n, SolverConfig(island_constraints=False)) is None
    on = SolverConfig(island_constraints=True)
    assert co.infeasible_line(n, on) is not None
    flow = SolverConfig(island_constraints=True, mode="pf")
    assert co.infeasible_line(n, flow) is None
    for fixed in ("capacity_run", "nameplate"):
        cfg = SolverConfig(island_constraints=True, fixed_sizes=fixed)
        assert co.infeasible_line(n, cfg) is None
    setattr(n, isl.OPERATIONAL_ATTR, True)  # a re-run of fixed sizes sets no cuts
    assert co.infeasible_line(n, on) is None


@pytest.mark.parametrize(
    "now, said", [("same", None), ("other", "Changed since then: project inputs")]
)
def test_a_guided_studys_solve_is_held_against_the_project(
    tmp_path, monkeypatch, now, said
):
    """The study solves a copy with its own settings: only the project's change makes the cuts old."""
    from services import study_solve

    ctx = PyPSAService.build_context()
    ctx.network, ctx.storage_dir = pypsa.Network(), str(tmp_path)
    found = {**co.found_for(tmp_path, co.inputs_of(ctx)), "rules": co.engine_rules()}
    if now == "other":
        found["project"] = "before"
    (tmp_path / isl.CUTS_FILE).write_text(
        json.dumps(
            {
                "found_for": found,
                "cuts": [
                    {
                        "period": 2030,
                        "hour": 0,
                        "scenario": "seamless",
                        "kind": "inertia",
                        "required": 9.0,
                    }
                ],
            }
        )
    )
    study = pypsa.Network()
    study.meta = {co.META_KEY: {**OLD, "applied": 1}}
    monkeypatch.setattr(study_solve, "fallback", lambda _ctx=None: {"network": study})
    note = co.note(ctx)
    assert note is None if said is None else said in note


def test_a_guided_studys_hours_are_held_against_the_project_too(tmp_path, monkeypatch):
    from services import study_solve

    ctx = PyPSAService.build_context()
    ctx.network, ctx.storage_dir = pypsa.Network(), str(tmp_path)
    cut = {"period": 2030, "hour": 0, "scenario": "seamless", "kind": "inertia", "required": 9.0}  # fmt: skip
    (tmp_path / isl.CUTS_FILE).write_text(json.dumps({"cuts": [cut]}))
    study = pypsa.Network()
    study.meta = {co.HOURS_KEY: {**OLD, "applied": 1}}
    monkeypatch.setattr(study_solve, "fallback", lambda _ctx=None: {"network": study})
    note = co.note(ctx)
    assert note.startswith("This hourly plan was solved with 1 frequency cut, and it is not known")  # fmt: skip


def test_the_page_and_the_workbook_explain_a_cut_alike():
    page = (
        pathlib.Path(__file__).parents[2]
        / "frontend/src/components/FrequencyCutsNote.tsx"
    ).read_text()
    text = re.search(r"CUTS_MEANING = (.*?)\n\n", page, re.S).group(1)
    assert "".join(re.findall(r"'([^']*)'", text)) == co.MEANING


@pytest.mark.parametrize(
    "meta, storage",
    [
        ({}, True),
        ({"version": co.VERSION, "applied": 0, "not_applied": 0}, True),
        (OLD, False),
    ],
)
def test_a_study_without_cuts_or_a_folder_is_not_held_against_the_project(
    tmp_path, meta, storage
):
    ctx = PyPSAService.build_context()
    ctx.network, ctx.storage_dir = pypsa.Network(), str(tmp_path) if storage else None
    study = pypsa.Network()
    study.meta = {co.META_KEY: meta} if meta else {}
    assert co._of_study(ctx, study) == (OLD if meta == OLD else None)
