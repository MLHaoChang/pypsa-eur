# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""The scenario bundle's forks and the chain on each (DC chain 31, PR A1):
the shared ledger, the per-fork overrides, and the comparison read from the
forks' own records. The acceptance tests come first. The durable run and
the routes are PR A2's (`test_scenario_bundle_routes.py`)."""

# ruff: noqa: F811 -- imported shared fixtures.
from __future__ import annotations

import json
import threading
from types import SimpleNamespace

import pytest

from services import chat_tools, project_meta, project_registry, study_chain
from services import template_marker as tm
from services.study import forks as F
from services.study import option_ranking as OR
from services.study_chain import bundle as B
from services.study_chain import bundle_chain as BC
from tests.test_template_marker import (  # noqa: F401
    baseline,
    dc_marker,
    eh_base,
    write_marker,
)

FORKS = [
    {"load_growth": 1.0},
    {"load_growth": 1.2},
    {"load_growth": 1.5, "availability_target": 0.99},
]


@pytest.fixture
def made(client, eh_base):
    """Three forks of the template base, as the bundle makes them."""
    with chat_tools._acting() as (db, user):
        base = project_registry.resolve_project(db, user, "Tool Baseline")
        rows = [
            F.create_bundle_fork(
                db,
                user.id,
                base_row=base,
                bundle_id="b1",
                slot=i,
                overrides=o,
                description=f"future {i}",
            )
            for i, o in enumerate(FORKS, 1)
        ]
        dirs = [project_registry.project_dir(r) for r in rows]
        names = [r.name for r in rows]
    return SimpleNamespace(base=eh_base, dirs=dirs, names=names)


def _run(made, slots=(1, 2, 3), run_id="r1"):
    for s in slots:
        BC.run_fork(made.dirs[s - 1], made.names[s - 1], run_id, threading.Event())


def _stage(d, stage):
    return next(s for s in study_chain.chain_state(d)["stages"] if s["stage"] == stage)


def _comparison(made):
    figures = OR.bundle_figures(
        [
            {
                "option_id": f"future-{i}",
                "label": name,
                "state": study_chain.chain_state(d),
                "result": BC.read_result(d),
            }
            for i, (d, name) in enumerate(zip(made.dirs, made.names), 1)
        ]
    )
    return figures


def _edit_base_ledger(base, ledger):
    write_marker(base.dir, {**base.meta, "ledger": ledger})


# ── acceptance ────────────────────────────────────────────────────────────


def test_a_base_ledger_edit_marks_all_three_forks_out_of_date(made):
    _run(made)
    assert [_stage(d, "planning")["status"] for d in made.dirs] == ["done"] * 3
    _edit_base_ledger(
        made.base, [{"item": "scr_min", "value": 4.0, "source": "template"}]
    )
    for d in made.dirs:
        inputs = _stage(d, "inputs")
        assert inputs["status"] == "out_of_date"
        assert "ledger:item:scr_min" in inputs["stale_because"]
        assert _stage(d, "planning")["status"] == "out_of_date"
    figures = _comparison(made)
    assert [f["cost"] for f in figures] == [None] * 3
    assert {f["reason"] for f in figures} == {
        "no lifecycle cost: the planning stage is out of date"
    }


def test_a_forks_override_survives_a_base_edit_of_the_same_key(made):
    _edit_base_ledger(
        made.base,
        [
            {"item": "scr_min", "value": 3.0, "source": "template"},
            {"key": "scenario/load_growth", "value": 1.0, "source": "template"},
        ],
    )
    _run(made)
    _edit_base_ledger(
        made.base,
        [
            {"item": "scr_min", "value": 3.0, "source": "template"},
            {"key": "scenario/load_growth", "value": 2.0, "source": "template"},
        ],
    )
    # Every fork overrides load_growth, so none follows the base's new value.
    assert [_stage(d, "inputs")["status"] for d in made.dirs] == ["done"] * 3
    for d, want in zip(made.dirs, (1.0, 1.2, 1.5)):
        ledger, _ = study_chain._ledger(d)
        assert [
            r["value"] for r in ledger if r.get("key") == "scenario/load_growth"
        ] == [want]
        assert project_meta.read_key(d, "scenario_overrides")["load_growth"] == want


def test_the_comparison_reads_each_forks_own_record(made):
    _run(made)
    totals = []
    for d in made.dirs:
        [art] = _stage(d, "planning")["record"]["artefacts"]
        table = json.loads((d / "scenario_bundle_result.json").read_text())
        assert art == {
            "kind": "table",
            "id": "scenario_bundle_result.json#r1",
            "label": "Lifecycle cost",
        }
        assert table["artefact_id"] == "scenario_bundle_result.json#r1"
        totals.append(table["lifecycle_cost"]["total"])
    assert totals[0] < totals[1] < totals[2]  # load ×1.0, ×1.2 and ×1.5
    figures = _comparison(made)
    assert [f["cost"] for f in figures] == totals
    out = OR.rank_lifecycle_cost(figures)
    assert [(r["option_id"], r["rank"]) for r in out["rows"]] == [
        ("future-1", 1),
        ("future-2", 2),
        ("future-3", 3),
    ]
    # The base has no planning record of its own: the figures are the forks'.
    assert _stage(made.base.dir, "planning")["status"] == "not_run"


def test_a_table_written_by_another_run_is_not_a_figure(made):
    _run(made, slots=(1,))
    table = BC.read_result(made.dirs[0])
    (made.dirs[0] / "scenario_bundle_result.json").write_text(
        json.dumps({**table, "artefact_id": "scenario_bundle_result.json#r2"})
    )
    [fig] = _comparison(made)[:1]
    assert (fig["cost"], fig["reason"]) == (
        None,
        "no lifecycle cost: the planning record's table cannot be read",
    )


# ── forks and the shared ledger ───────────────────────────────────────────


def test_a_fork_reads_the_base_ledger_through_its_parent(made):
    for d in made.dirs:
        assert not (d / tm.MARKER_FILE).exists()
        assert tm.resolve(d) == tm.Marker(tm.BASE, made.base.dir / tm.MARKER_FILE)
        meta = json.loads((d / "metadata.json").read_text())
        assert meta["owner_bundle_base"] == made.base.id
        assert meta["owner_bundle_id"] == "b1"
        assert "owner_base_project" not in meta and "owner_study_id" not in meta


def _set_meta(d, **values):
    meta = json.loads((d / "metadata.json").read_text())
    for k, v in values.items():
        if v is None:
            meta.pop(k, None)
        else:
            meta[k] = v
    (d / "metadata.json").write_text(json.dumps(meta))


def test_a_fork_whose_owner_key_names_another_base_reads_no_marker(made):
    _set_meta(made.dirs[0], owner_bundle_base="00000000-0000-0000-0000-000000000000")
    assert tm.resolve(made.dirs[0]).state == tm.NONE


def test_a_study_fork_of_the_same_base_still_reads_no_marker(made):
    _set_meta(made.dirs[0], owner_bundle_base=None, owner_base_project=made.base.id)
    assert tm.resolve(made.dirs[0]).state == tm.NONE


def test_ownership_needs_the_metadata_and_the_database_parent(made):
    with chat_tools._acting() as (db, user):
        base = project_registry.resolve_project(db, user, "Tool Baseline")
        row = project_registry.resolve_project(db, user, made.names[0])
        assert F.is_bundle_owned(row, bundle_id="b1", base_uuid=str(base.id))
        assert not F.is_bundle_owned(row, bundle_id="b2", base_uuid=str(base.id))
        assert not F.is_study_owned(row, study_id="b1", base_uuid=str(base.id))
        assert [r.name for r in F.bundle_forks(db, base, "b1")] == made.names
        _set_meta(made.dirs[0], owner_bundle_base="elsewhere")
        assert not F.is_bundle_owned(row, bundle_id="b1", base_uuid=str(base.id))


def test_a_name_taken_is_refused_never_replaced(made):
    with chat_tools._acting() as (db, user):
        base = project_registry.resolve_project(db, user, "Tool Baseline")
        with pytest.raises(F.ForkError) as err:
            F.create_bundle_fork(
                db,
                user.id,
                base_row=base,
                bundle_id="b9",
                slot=1,
                overrides={},
                description="again",
            )
    assert err.value.code == "fork_name_taken"
    assert project_meta.read_key(made.dirs[0], "owner_bundle_id") == "b1"


def test_deleting_a_bundle_fork_checks_its_owner(made):
    with chat_tools._acting() as (db, user):
        base = project_registry.resolve_project(db, user, "Tool Baseline")
        row = project_registry.resolve_project(db, user, made.names[2])
        assert not F.delete_bundle_fork(db, row, bundle_id="b2", base_uuid=str(base.id))
        assert F.delete_bundle_fork(db, row, bundle_id="b1", base_uuid=str(base.id))
        assert [r.name for r in F.bundle_forks(db, base, "b1")] == made.names[:2]
    assert not made.dirs[2].exists()


def test_forks_are_listed_as_bundle_children(client, made):
    rows = {p["name"]: p for p in client.get("/api/projects/").json()}
    for name in made.names:
        assert rows[name]["bundle_owned"] is True
        assert rows[name]["owner_bundle_id"] == "b1"
        assert rows[name]["parent_project"] == "Tool Baseline"
        assert rows[name]["study_owned"] is False
    assert rows["Tool Baseline"]["bundle_owned"] is False


def test_deleting_the_base_while_its_forks_exist_is_refused_by_name(client, made):
    """C8: the base delete is refused (no silent cascade); the refusal names
    the three forks, and the base and forks stay."""
    r = client.delete("/api/projects/Tool Baseline")
    assert r.status_code == 409
    detail = r.json()["detail"]
    assert detail["error_kind"] == "descendants_exist"
    assert sorted(detail["descendants"]) == sorted(made.names)
    rows = {p["name"] for p in client.get("/api/projects/").json()}
    assert {"Tool Baseline", *made.names} <= rows


# ── the chain on a fork ───────────────────────────────────────────────────


def test_skipped_stages_say_no_runner_and_later_stages_stay_not_run(made):
    _run(made, slots=(1,))
    stages = {s["stage"]: s for s in study_chain.chain_state(made.dirs[0])["stages"]}
    for name in ("inputs", "planning"):
        assert stages[name]["status"] == "done"
    for name in ("load", "time_base", "ram"):
        assert stages[name]["status"] == "skipped"
        assert stages[name]["record"]["reason"] == "no runner yet"
    for name in ("dispatch", "dynamics", "report"):
        assert stages[name]["status"] == "not_run"


def test_the_comparison_names_each_forks_skipped_stages(made):
    _run(made)
    for fig in _comparison(made):
        assert fig["skipped_stages"] == [
            "Load and load-side BESS",
            "Time base",
            "Reliability (RAM)",
        ]
        assert fig["judged_on"] == (
            "judged on capacity planning with Load and load-side "
            "BESS, Time base and Reliability (RAM) not run"
        )


def test_a_registered_runner_runs_its_stage_instead_of_skipping_it(made, monkeypatch):
    ran = []

    def stub_load(r):
        ran.append(r.fork_name)
        study_chain.record_stage(
            r.fork_dir, "load", network_fingerprint=r.network_fingerprint
        )

    monkeypatch.setitem(BC.STAGE_RUNNERS, "load", stub_load)
    _run(made, slots=(1,))
    assert ran == [made.names[0]]
    assert _stage(made.dirs[0], "load")["status"] == "done"
    for name in ("time_base", "ram"):
        assert _stage(made.dirs[0], name)["status"] == "skipped"
    [fig] = _comparison(made)[:1]
    assert fig["skipped_stages"] == ["Time base", "Reliability (RAM)"]


def test_the_records_carry_the_forks_overrides_as_assumptions(made):
    _run(made, slots=(3,))
    rec = _stage(made.dirs[2], "inputs")["record"]
    assert rec["assumptions"] == [
        {
            "item": "Scenario load growth factor",
            "provenance": "user",
            "moves_result": True,
            "value": 1.5,
            "unit": "factor",
            "source": "scenario override",
        },
        {
            "item": "Scenario availability target",
            "provenance": "user",
            "moves_result": False,
            "value": 0.99,
            "unit": "fraction",
            "source": "scenario override",
        },
    ]
    assert "key:scenario/availability_target" in rec["inputs"]["ledger"]


def test_opening_a_fork_after_its_run_reads_fresh(client, made):
    _run(made, slots=(1,))
    r = client.get(f"/api/projects/{made.names[0]}")  # opens it
    assert r.status_code == 200, r.text
    chain = client.get(f"/api/projects/{made.names[0]}/study-chain").json()
    planning = next(s for s in chain["stages"] if s["stage"] == "planning")
    assert (planning["status"], planning["freshness"]) == ("done", "fresh")


def test_changing_one_override_marks_only_that_fork_out_of_date(made):
    _run(made)
    project_meta.update_key(
        made.dirs[1], "scenario_overrides", lambda _: {"load_growth": 1.3}
    )
    assert [_stage(d, "inputs")["status"] for d in made.dirs] == [
        "done",
        "out_of_date",
        "done",
    ]
    assert [_stage(d, "planning")["status"] for d in made.dirs] == [
        "done",
        "out_of_date",
        "done",
    ]


def test_an_unreadable_fork_override_block_is_a_named_problem(made):
    _set_meta(made.dirs[0], scenario_overrides={"load_growth": "lots"})
    chain = study_chain.chain_state(made.dirs[0])
    assert chain["ledger"] == {
        "compared": False,
        "note": "the scenario overrides cannot be read: load_growth must be a finite number",
    }
    with pytest.raises(BC.StepRefused) as err:
        BC.run_fork(made.dirs[0], made.names[0], "r1", threading.Event())
    assert err.value.reason == (
        "the scenario overrides cannot be read: load_growth must be a finite number"
    )


def test_a_failing_planning_stage_is_marked_failed_and_keeps_the_last_record(
    made, monkeypatch
):
    _run(made, slots=(2,))
    before = _stage(made.dirs[1], "planning")["record"]

    def refuse(r):
        raise BC.StepRefused("the optimisation found no answer (infeasible)")

    monkeypatch.setitem(BC.STAGE_RUNNERS, "planning", refuse)
    with pytest.raises(BC.StepRefused):
        _run(made, slots=(2,), run_id="r2")
    planning = _stage(made.dirs[1], "planning")
    assert planning["status"] == "failed"
    assert (
        planning["attempt"]["reason"] == "the optimisation found no answer (infeasible)"
    )
    assert planning["record"] == before


def test_a_stop_before_a_stage_is_recorded_as_stopped(made):
    stop = threading.Event()
    stop.set()
    with pytest.raises(BC.StepAborted):
        BC.run_fork(made.dirs[0], made.names[0], "r1", stop)
    assert _stage(made.dirs[0], "inputs")["status"] == "not_run"


def test_a_save_of_a_fork_keeps_its_bundle_keys(client, made):
    from routers import projects

    assert projects._SCENARIO_BUNDLE_META_KEYS == (
        *F.BUNDLE_OWNER_KEYS,
        B.OVERRIDES_KEY,
        B.META_KEY,
    )
    assert projects._SCENARIO_BUNDLE_META_KEYS == (
        "owner_bundle_id",
        "owner_bundle_base",
        "scenario_overrides",
        "scenario_bundle",
    )
    assert client.get(f"/api/projects/{made.names[1]}").status_code == 200  # opens it
    assert client.post(f"/api/projects/{made.names[1]}").status_code == 200  # saves it
    meta = json.loads((made.dirs[1] / "metadata.json").read_text())
    assert meta["scenario_overrides"] == {"load_growth": 1.2}
    assert (meta["owner_bundle_id"], meta["owner_bundle_base"]) == ("b1", made.base.id)
