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
        BC.run_fork(
            made.dirs[s - 1],
            made.names[s - 1],
            run_id,
            threading.Event(),
            read_keys=BC.B.SCENARIO_READ_KEYS,
        )


def _stage(d, stage):
    return next(s for s in study_chain.chain_state(d)["stages"] if s["stage"] == stage)


def _comparison(made):
    figures = OR.bundle_figures(
        [
            {
                "option_id": f"future-{i}",
                "label": name,
                "state": BC.comparison_state(d, name),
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


def test_a_plain_branch_still_reads_its_parents_marker(made):
    _set_meta(made.dirs[0], owner_bundle_base=None, owner_bundle_id=None)
    assert tm.resolve(made.dirs[0]) == tm.Marker(
        tm.BASE, made.base.dir / tm.MARKER_FILE
    )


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
        # The metadata names the bundle and base; the database parent does not.
        for parent in (None, row.id):
            other = SimpleNamespace(
                parent_project_id=parent, storage_path=row.storage_path
            )
            assert not F.is_bundle_owned(other, bundle_id="b1", base_uuid=str(base.id))
        assert not F.is_bundle_owned(None, bundle_id="b1", base_uuid=str(base.id))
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


def test_a_fork_whose_owner_key_names_another_base_is_not_listed_as_bundle_owned(
    client, made
):
    """The list's mark needs the owner key to name the database parent, not
    only a bundle id (``projects._mark_study_owned``)."""
    _set_meta(made.dirs[0], owner_bundle_base="00000000-0000-0000-0000-000000000000")
    rows = {p["name"]: p for p in client.get("/api/projects/").json()}
    assert rows[made.names[0]]["bundle_owned"] is False
    assert rows[made.names[0]].get("owner_bundle_id") is None
    assert rows[made.names[1]]["bundle_owned"] is True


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
    for name in ("load", "time_base"):
        assert stages[name]["status"] == "skipped"
        assert stages[name]["record"]["reason"] == "no runner yet"
    # DC chain 17: RAM has a runner; without a target it is skipped and says so.
    assert stages["ram"]["status"] == "skipped"
    assert stages["ram"]["record"]["reason"] == BC.RAM_NO_TARGET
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
            "moves_result": True,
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


def test_closed_forks_of_a_site_without_the_load_keep_their_cost(made, monkeypatch):
    from services import site_facts

    def has(project_dir, network):
        return None if network is None else False

    monkeypatch.setattr(site_facts, "project_has_data_centre", has)
    before = _comparison(made)
    _run(made)
    for d, name in zip(made.dirs, made.names):
        rows = {s["stage"]: s for s in BC.comparison_state(d, name)["stages"]}
        assert rows["load"]["status"] == "not_applicable"
        # a skipped stage asks the fork's own network too
        pinned = rows["time_base"]["record"]["inputs"]["upstream"]["load"]
        assert (rows["time_base"]["status"], pinned) == ("skipped", "not_applicable")
        assert (rows["planning"]["status"], rows["planning"]["freshness"]) == ("done", "fresh")  # fmt: skip
    assert _comparison(made) != before
    assert "was not compared" not in json.dumps(_comparison(made), default=str)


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
        BC.run_fork(
            made.dirs[0],
            made.names[0],
            "r1",
            threading.Event(),
            read_keys=BC.B.SCENARIO_READ_KEYS,
        )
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
        BC.run_fork(
            made.dirs[0], made.names[0], "r1", stop, read_keys=BC.B.SCENARIO_READ_KEYS
        )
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


# ── run_fork's refusals and failures ──────────────────────────────────────


def _refusal(made, **kw):
    with pytest.raises(BC.StepRefused) as err:
        BC.run_fork(
            made.dirs[0],
            made.names[0],
            "r1",
            threading.Event(),
            **kw,
            read_keys=BC.B.SCENARIO_READ_KEYS,
        )
    return err.value.reason


def test_overrides_that_cannot_be_read_without_a_problem_are_refused(made, monkeypatch):
    monkeypatch.setattr(B, "read_overrides", lambda d, *keys: (None, None))
    assert _refusal(made) == "the scenario overrides cannot be read"


def test_a_stale_saved_fork_is_refused_with_its_reason(made, monkeypatch):
    from services import ic_sensitivity as ics

    def stale(*a):
        raise ics.StepStale("the saved files changed during the load")

    monkeypatch.setattr(ics, "_load_saved", stale)
    assert _refusal(made) == "the saved files changed during the load"


def test_a_network_without_a_fingerprint_is_refused(made, monkeypatch):
    from services.provenance_graph import runs

    monkeypatch.setattr(runs, "input_fingerprint", lambda ctx, exact: "")
    assert _refusal(made) == "the fork's network cannot be fingerprinted"


@pytest.mark.parametrize(
    "problem,reason",
    [
        ("the template marker cannot be read", "the template marker cannot be read"),
        (None, "the ledger cannot be read"),
    ],
)
def test_an_unreadable_ledger_is_refused(made, monkeypatch, problem, reason):
    monkeypatch.setattr(study_chain, "_ledger", lambda d: (None, problem))
    assert _refusal(made) == reason
    assert _stage(made.dirs[0], "inputs")["status"] == "not_run"


def _members(monkeypatch):
    """The base network is not hourly, so the stress bundle is stubbed."""
    from services.adequacy import stress_bundle as SB

    members = [{"id": m, "time_base": []} for m in ("best", "average", "worst")]
    monkeypatch.setattr(
        SB, "bundles_by_period", lambda n, d: {None: {"members": members}}
    )


def test_a_member_gone_from_the_bundle_fails_planning_by_name(made, monkeypatch):
    _members(monkeypatch)
    project_meta.update_key(
        made.dirs[0], "scenario_overrides", lambda _: {"stress_member": "hottest"}
    )
    reason = "the stress member 'hottest' is not in the bundle"
    assert _refusal(made) == reason
    planning = _stage(made.dirs[0], "planning")
    assert (planning["status"], planning["attempt"]["reason"]) == ("failed", reason)


def _solve_stub(calls, result=("ok", "optimal"), stop=False):
    def solve(cfg, n, lock, stop_event, q, state_update, uc_check):
        calls.append(n)
        if stop:
            stop_event.set()
        return result

    return solve


def test_a_stop_before_the_solve_never_solves(made, monkeypatch):
    stop, calls = threading.Event(), []

    def apply(n, overrides, *, member, scenarios):
        stop.set()
        return []

    monkeypatch.setattr(B, "apply_overrides", apply)
    with pytest.raises(BC.StepAborted):
        BC.run_fork(
            made.dirs[0],
            made.names[0],
            "r1",
            stop,
            solve=_solve_stub(calls),
            read_keys=BC.B.SCENARIO_READ_KEYS,
        )
    assert calls == []
    planning = _stage(made.dirs[0], "planning")
    assert (planning["status"], planning["attempt"]["reason"]) == ("failed", "stopped")


def test_a_stop_during_the_solve_writes_no_table(made):
    calls = []
    with pytest.raises(BC.StepAborted):
        BC.run_fork(
            made.dirs[0],
            made.names[0],
            "r1",
            threading.Event(),
            solve=_solve_stub(calls, stop=True),
            read_keys=BC.B.SCENARIO_READ_KEYS,
        )
    assert len(calls) == 1
    assert not (made.dirs[0] / BC.RESULT_FILE).exists()
    assert _stage(made.dirs[0], "planning")["attempt"]["reason"] == "stopped"


@pytest.mark.parametrize(
    "result,reason",
    [
        (("warning", "infeasible"), "the optimisation found no answer (infeasible)"),
        (("warning", ""), "the optimisation found no answer (warning)"),
    ],
)
def test_a_solve_with_no_answer_is_refused(made, result, reason):
    assert _refusal(made, solve=_solve_stub([], result)) == reason
    assert not (made.dirs[0] / BC.RESULT_FILE).exists()


def test_a_solved_network_without_a_lifecycle_cost_is_refused(made, monkeypatch):
    from services.study_chain import lifecycle_cost as LC

    monkeypatch.setattr(LC, "from_network", lambda n, cfg: None)
    assert _refusal(made, solve=_solve_stub([])) == (
        "the solved network has no lifecycle cost"
    )


def test_the_table_carries_the_run_id_and_the_run_notes(made):
    _run(made, slots=(1,))
    table = BC.read_result(made.dirs[0])
    # DC chain 17: planning says when no RAM floor was held (GK A on #2690, 4).
    assert (table["run_id"], table["notes"]) == (
        "r1",
        # The composed note as the reader sees it (UX (48) on #2690, 2).
        [
            "No firm floor is held: the study basis and the scenario give no "
            "availability target."
        ],
    )


def test_only_a_skipped_stage_that_reads_the_network_pins_it(made, monkeypatch):
    monkeypatch.delitem(BC.STAGE_RUNNERS, "inputs")
    _run(made, slots=(1,))
    stages = {s["stage"]: s for s in study_chain.chain_state(made.dirs[0])["stages"]}
    assert stages["inputs"]["status"] == "skipped"
    assert stages["inputs"]["record"]["inputs"]["network"] is None
    fp = stages["planning"]["record"]["inputs"]["network"]
    assert fp
    for name in ("load", "time_base", "ram"):
        assert stages[name]["record"]["inputs"]["network"] == fp


@pytest.mark.parametrize(
    "exc,reason", [(BC.StepAborted(), "stopped"), (RuntimeError("x"), "internal error")]
)
def test_a_runner_that_raises_marks_its_attempt_and_raises_on(
    made, monkeypatch, exc, reason
):
    def boom(r):
        raise exc

    monkeypatch.setitem(BC.STAGE_RUNNERS, "planning", boom)
    with pytest.raises(type(exc)):
        _run(made, slots=(1,))
    planning = _stage(made.dirs[0], "planning")
    assert (planning["status"], planning["attempt"]["reason"]) == ("failed", reason)


@pytest.mark.parametrize("slot", [2, 3])
def test_a_fork_stresses_its_own_member_not_the_first(made, monkeypatch, slot):
    _members(monkeypatch)
    want = ("best", "average", "worst")[slot - 1]
    project_meta.update_key(
        made.dirs[0], "scenario_overrides", lambda _: {"stress_member": want}
    )
    seen = []

    def apply(n, overrides, *, member, scenarios):
        seen.append(member["id"])
        raise B.BundleError("x", "seen")

    monkeypatch.setattr(B, "apply_overrides", apply)
    assert _refusal(made) == "seen"
    assert seen == [want]


# ── GK A C6: a closed fork is judged on its saved network ────────────────


def _edit_saved_network(made, slot):
    """Edit the fork's saved network without opening it: load the saved
    project as a private context, change a load and save it as the app does."""
    from routers import projects
    from services import ic_sensitivity as ics

    d, name = made.dirs[slot - 1], made.names[slot - 1]
    ctx = ics._load_saved(str(d), name)
    n = ctx.network
    load = n.loads.index[0]
    if load in n.loads_t.p_set.columns:
        n.loads_t.p_set[load] = n.loads_t.p_set[load] * 2
    else:
        n.loads.loc[load, "p_set"] = n.loads.at[load, "p_set"] * 2 + 1.0
    projects._save_context(ctx, name, storage_dir=d)


def test_an_edited_and_closed_fork_is_out_of_date_and_not_ranked(made):
    _run(made)
    _edit_saved_network(made, 2)
    state = BC.comparison_state(made.dirs[1], made.names[1])
    planning = next(s for s in state["stages"] if s["stage"] == "planning")
    assert (planning["status"], planning["freshness"]) == ("out_of_date", "stale")
    assert "network" in planning["stale_because"]
    figures = _comparison(made)
    assert [f["cost"] is not None for f in figures] == [True, False, True]
    assert (
        figures[1]["reason"] == "no lifecycle cost: the planning stage is out of date"
    )
    out = OR.rank_lifecycle_cost(figures)
    assert [(r["option_id"], r["rank"]) for r in out["rows"]] == [
        ("future-1", 1),
        ("future-3", 2),
        ("future-2", None),
    ]


def test_an_unedited_closed_fork_reads_fresh_on_its_saved_network(made):
    _run(made, slots=(1,))
    state = BC.comparison_state(made.dirs[0], made.names[0])
    planning = next(s for s in state["stages"] if s["stage"] == "planning")
    assert (planning["status"], planning["freshness"]) == ("done", "fresh")
    assert state["network"] == {"compared": True, "note": None}


@pytest.mark.parametrize(
    "fail,note",
    [
        ("stale", "the saved files changed during the load"),
        ("broken", BC.SAVED_UNREADABLE),
        ("no_fp", BC.SAVED_NO_FINGERPRINT),
    ],
)
def test_a_closed_fork_whose_saved_network_cannot_be_compared_is_not_ranked(
    made, monkeypatch, fail, note
):
    from services import ic_sensitivity as ics
    from services.provenance_graph import runs

    _run(made)

    def load(*a):
        if fail == "stale":
            raise ics.StepStale("the saved files changed during the load")
        raise OSError("gone")

    if fail == "no_fp":
        monkeypatch.setattr(
            runs, "input_digest_set", lambda ctx, exact: (None, frozenset())
        )
    else:
        monkeypatch.setattr(ics, "_load_saved", load)
    for fig in _comparison(made):
        assert (fig["cost"], fig["reason"]) == (
            None,
            f"no lifecycle cost: the planning record was not compared ({note})",
        )


def test_an_open_forks_live_probe_is_used_as_given(made, monkeypatch):
    from services import ic_sensitivity as ics

    _run(made, slots=(1,))
    monkeypatch.setattr(ics, "_load_saved", lambda *a: pytest.fail("loaded"))
    live = study_chain.NetworkProbe("other", None)
    state = BC.comparison_state(made.dirs[0], made.names[0], live)
    planning = next(s for s in state["stages"] if s["stage"] == "planning")
    assert "network" in planning["stale_because"]
    busy = study_chain.NetworkProbe(None, study_chain.BUSY)
    state = BC.comparison_state(made.dirs[0], made.names[0], busy)
    assert state["network"] == {"compared": False, "note": study_chain.BUSY}


# ── GK A C3: a stress member's inputs are pinned ──────────────────────────


def _heat(mult=1.3):
    return {
        "id": "heat",
        "name": "Heat wave",
        "kind": "parametric",
        "frequency_per_year": 0.05,
        "electrical_load_multiplier": mult,
        "renewable_availability_multiplier": 0.5,
    }


@pytest.mark.parametrize(("weather", "marked"), [(0.5, True), (1.0, False)])
def test_a_run_from_before_weak_weather_reached_every_unit_is_out_of_date(
    made, weather, marked
):
    """E4-48: such a run left units with failure data at full output. Other stresses stand."""
    from harness.guards import fingerprint
    from services.adequacy import stress as ST

    ST.save_scenarios(
        made.dirs[0], [{**_heat(), "renewable_availability_multiplier": weather}]
    )
    row, problem = B.stress_inputs_row(made.dirs[0])
    before = fingerprint(
        {
            "scenarios": ST.load_scenarios(made.dirs[0]),
            "bundle": ST.load_bundle_config(made.dirs[0]),
        }
    )
    assert problem is None and (row["value"] != before) is marked


def test_editing_a_forks_stress_scenario_marks_it_out_of_date(made, monkeypatch):
    from services.adequacy import stress as ST

    _members(monkeypatch)
    ST.save_scenarios(made.dirs[0], [_heat()])
    project_meta.update_key(
        made.dirs[0], "scenario_overrides", lambda _: {"stress_member": "worst"}
    )
    _run(made, slots=(1, 2))
    assert [_stage(d, "planning")["status"] for d in made.dirs[:2]] == ["done"] * 2
    assert (
        B.STRESS_INPUTS.replace("scenario/", "key:scenario/")
        in (_stage(made.dirs[0], "planning")["record"]["inputs"]["ledger"])
    )
    ST.save_scenarios(made.dirs[0], [_heat(1.5)])
    planning = _stage(made.dirs[0], "planning")
    assert planning["status"] == "out_of_date"
    inputs = _stage(made.dirs[0], "inputs")
    assert inputs["stale_because"] == ["ledger:key:scenario/stress_inputs"]
    # A fork without a stress member pins no sidecar: its own edit leaves it.
    ST.save_scenarios(made.dirs[1], [_heat(1.5)])
    assert _stage(made.dirs[1], "planning")["status"] == "done"
    ledger, _ = study_chain._ledger(made.dirs[1])
    assert B.STRESS_INPUTS not in [r.get("key") for r in ledger]


def test_editing_the_stress_bundle_settings_marks_the_fork_out_of_date(
    made, monkeypatch
):
    from services.adequacy import stress as ST

    _members(monkeypatch)
    project_meta.update_key(
        made.dirs[0], "scenario_overrides", lambda _: {"stress_member": "worst"}
    )
    _run(made, slots=(1,))
    assert _stage(made.dirs[0], "planning")["status"] == "done"
    (made.dirs[0] / ST.SIDECAR_NAME).write_text(
        json.dumps({"__schema__": ST.SCHEMA, "scenarios": [], "bundle": {"seed": 7}})
    )
    assert _stage(made.dirs[0], "planning")["status"] == "out_of_date"


def test_an_unreadable_stress_sidecar_makes_a_stress_forks_ledger_unreadable(
    made, monkeypatch
):
    from services.adequacy import stress as ST

    project_meta.update_key(
        made.dirs[0], "scenario_overrides", lambda _: {"stress_member": "worst"}
    )
    (made.dirs[0] / ST.SIDECAR_NAME).write_text("{not json")
    ledger, problem = study_chain._ledger(made.dirs[0])
    assert ledger is None
    assert problem.startswith("the stress scenarios cannot be read: ")
    (made.dirs[0] / ST.SIDECAR_NAME).write_text(
        json.dumps({"__schema__": ST.SCHEMA, "scenarios": [], "bundle": {"x": 1}})
    )
    assert study_chain._ledger(made.dirs[0]) == (
        None,
        "the stress bundle settings cannot be read: bundle has unknown settings ['x']",
    )
    assert _refusal(made).startswith("the stress bundle settings cannot be read")


# ── a corrupt metadata.json (disclosed in the PR body) ────────────────────


def test_a_corrupt_metadata_file_makes_a_plain_projects_ledger_unreadable(made):
    """The ledger now reads the project's overrides from metadata.json, so a
    corrupt file names a ledger problem as well as the store problem it
    already gave. The chain was unreadable before too."""
    d = made.base.dir
    (d / "metadata.json").write_text("{not json")
    assert study_chain._ledger(d) == (None, "metadata.json cannot be read")
    chain = study_chain.chain_state(d)
    assert chain["readable"] is False
    assert chain["ledger"] == {
        "compared": False,
        "note": "metadata.json cannot be read",
    }
    assert {s["status"] for s in chain["stages"]} == {"unreadable"}
    with pytest.raises(study_chain.StudyChainStoreError) as err:
        study_chain.record_stage(d, "inputs", ledger_keys=["item:scr_min"])
    assert str(err.value) == "metadata.json cannot be read; nothing recorded"


# ── DC coherence C#01: multi-period members and plain refusals ────────────


def test_c01_a_multi_period_member_is_applied_per_period_and_stated(made, monkeypatch):
    """GK A C1-1, C1-4: one member per investment period, each applied to its
    own period, and the planning record names the periods."""
    from services.adequacy import stress_bundle as SB

    def members(tag):
        return {
            "members": [{"id": m, "tag": tag} for m in ("best", "average", "worst")]
        }

    monkeypatch.setattr(
        SB, "bundles_by_period", lambda n, d: {2030: members("a"), 2035: members("b")}
    )
    calls = []

    def apply(n, member, scenarios, period=None):
        calls.append((period, member["id"], member["tag"]))
        return []

    monkeypatch.setattr(B, "apply_stress_member", apply)
    project_meta.update_key(
        made.dirs[0], "scenario_overrides", lambda _: {"stress_member": "worst"}
    )
    _run(made, slots=(1,))
    assert calls == [(2030, "worst", "a"), (2035, "worst", "b")]
    rec = _stage(made.dirs[0], "planning")["record"]
    assert B.basis_assumption([2030, 2035]) in rec["assumptions"]
    assert "one set per investment period (2030, 2035)" in json.dumps(rec)


def test_c01_a_base_the_bundle_cannot_host_fails_planning_in_plain_words(made):
    """GK A C1-2: the real bundle on a time base that is not a whole calendar
    year is a named refusal with the next action, never "internal error"."""
    project_meta.update_key(
        made.dirs[0], "scenario_overrides", lambda _: {"stress_member": "worst"}
    )
    reason = _refusal(made)
    assert reason.endswith(B.BUNDLE_NEXT_ACTION) and "internal error" not in reason
    planning = _stage(made.dirs[0], "planning")
    assert (planning["status"], planning["attempt"]["reason"]) == ("failed", reason)


def test_dc17_a_network_without_a_diagram_skips_ram_and_says_why(made):
    BC.run_fork(
        made.dirs[2],
        made.names[2],
        "r1",
        threading.Event(),
        solve=_solve_stub([]),
        read_keys=BC.B.SCENARIO_READ_KEYS,
    )
    ram = _stage(made.dirs[2], "ram")
    assert ram["status"] == "skipped"
    # The diagram's exception goes to the log, never the note (UX (48), 1).
    assert ram["record"]["reason"] == BC.RAM_NO_DIAGRAM


def _dc17_three_units(monkeypatch, q=0.05):
    """A stub diagram over the fork copy's first three generators, two of
    them added to the copy, each 10 MW at ``q``."""
    from services.adequacy import rbd

    def diagram(n, **_kw):
        units = tuple(
            rbd.Component(g, q, 10.0, 10.0, "library")
            for g in list(n.generators.index)[:3]
        )
        return rbd.RBDModel(
            rbd.Series("System", (rbd.KofN("Supply", units, threshold_mw=5.0),)),
            assumptions={"critical_peak_mw": 5.0},
        )

    monkeypatch.setattr(rbd, "template_rbd", diagram)
    real_apply = B.apply_overrides

    def apply(n, overrides, **kw):
        for g in ("x1", "x2"):
            n.add("Generator", g, bus=n.buses.index[0], p_nom=10.0)
        return real_apply(n, overrides, **kw)

    monkeypatch.setattr(B, "apply_overrides", apply)


def test_dc17_without_an_override_the_target_is_the_basis_lole(made, monkeypatch):
    _dc17_three_units(monkeypatch)
    # 8.76 h/yr of expected shortfall is 0.999 availability.
    # The criterion comes from the project's reliability goal; the RAM stage
    # reads it through the study basis (DC 40c: set where it lives).
    path = made.dirs[0] / "solver_config.json"
    cfg = json.loads(path.read_text()) if path.exists() else {}
    path.write_text(json.dumps({**cfg, "target_lole_h": 8.76}))
    BC.run_fork(
        made.dirs[0],
        made.names[0],
        "r1",
        threading.Event(),
        solve=_solve_stub([]),
        read_keys=BC.B.SCENARIO_READ_KEYS,
    )
    ram = _stage(made.dirs[0], "ram")
    assert ram["status"] == "done", ram["record"]
    stored = json.loads((made.dirs[0] / BC.RAM_FILE).read_text())
    assert stored["target_availability"] == pytest.approx(0.999)
    # 3 units at q = 0.05: P(>1 out) = 0.00725, P(>2 out) = 0.000125, so k = 2.
    assert stored["floor"]["k"] == 2 and stored["floor"]["cover_mw"] == 20.0


def test_dc17_a_fleet_that_must_all_be_out_skips_ram_and_planning_says_so(
    made, monkeypatch
):
    _dc17_three_units(monkeypatch, q=0.5)
    BC.run_fork(
        made.dirs[2],
        made.names[2],
        "r1",
        threading.Event(),
        solve=_solve_stub([]),
        read_keys=BC.B.SCENARIO_READ_KEYS,
    )
    ram = _stage(made.dirs[2], "ram")
    assert ram["status"] == "skipped"
    assert ram["record"]["reason"].startswith(BC.RAM_NO_FLOOR)
    notes = json.loads((made.dirs[2] / BC.RESULT_FILE).read_text())["notes"]
    assert ram["record"]["reason"] in notes


def test_dc17_the_ram_stage_hands_its_floor_to_planning(made, monkeypatch):
    """DC chain 17: the fork with an availability target records the RAM
    exchange, each row citing its run, and planning holds the floor."""
    _dc17_three_units(monkeypatch)
    seen = []

    def solve(cfg, n, lock, stop_event, q, state_update, uc_check):
        seen.append(cfg)
        return ("ok", "optimal")

    BC.run_fork(
        made.dirs[2],
        made.names[2],
        "r1",
        threading.Event(),
        solve=solve,
        read_keys=BC.B.SCENARIO_READ_KEYS,
    )
    ram = _stage(made.dirs[2], "ram")
    assert ram["status"] == "done", ram["record"]
    rows = ram["record"]["constraints_out"]
    assert rows and all(r["run"] == f"{BC.RAM_FILE}#r1" for r in rows)
    stored = json.loads((made.dirs[2] / BC.RAM_FILE).read_text())
    assert stored["target_availability"] == 0.99 and stored["rows"] == rows
    # No groups stored: neither the file nor the record names any (1b).
    assert set(stored) == {
        "artefact_id",
        "run_id",
        "target_availability",
        "floor",
        "check",
        "rows",
        "basis_note",
    }
    assert not any("common-cause" in a["item"] for a in ram["record"]["assumptions"])
    # 3 units at q = 0.05: P(>0 out) = 0.142625, P(>1 out) = 0.00725, so k = 1.
    assert "firm_cover_mw" in {r["key"] for r in rows}, stored["floor"]
    floor = next(r for r in rows if r["key"] == "firm_cover_mw")
    assert floor["value"] == 10.0
    assert seen and seen[0].reserve_margin > 0
    # The planning record pins the RAM record upstream: a RAM rerun stales it.
    planning = study_chain.stored_records(made.dirs[2])["planning"]
    assert "ram" in planning["inputs"]["upstream"]


def test_dc72_the_ram_stage_names_stored_groups_it_does_not_model(made, monkeypatch):
    """DC chain 72 PR 1b: the exchange treats members as independent, so a
    fork that stores common-cause groups says so in its RAM file and in the
    stage's assumptions."""
    from services.adequacy import ram_inputs

    _dc17_three_units(monkeypatch)
    group = {"name": "gas", "kind": "gas_supply", "members": ["a", "b"], "beta": 0.1}
    (made.dirs[2] / ram_inputs.CC_FILE).write_text(
        json.dumps({"schema": ram_inputs.SCHEMA, "version": 1, "groups": [group]})
    )
    BC.run_fork(
        made.dirs[2],
        made.names[2],
        "r1",
        threading.Event(),
        solve=lambda *a, **k: ("ok", "optimal"),
        read_keys=BC.B.SCENARIO_READ_KEYS,
    )
    ram = _stage(made.dirs[2], "ram")
    assert ram["status"] == "done", ram["record"]
    note = "1 common-cause group stored, not modelled here"
    stored = json.loads((made.dirs[2] / BC.RAM_FILE).read_text())
    assert stored["common_cause_note"] == note
    assert {"item": note, "provenance": "assumed", "moves_result": True} in (
        ram["record"]["assumptions"]
    )


def test_dc72_the_ram_stage_names_stored_windows_it_does_not_model(made, monkeypatch):
    """DC chain 72 PR 2b: nor does the exchange read the maintenance windows;
    a fork that stores both says so for each, windows after groups."""
    from services.adequacy import ram_inputs

    _dc17_three_units(monkeypatch)
    group = {"name": "gas", "kind": "gas_supply", "members": ["a", "b"], "beta": 0.1}
    (made.dirs[2] / ram_inputs.CC_FILE).write_text(
        json.dumps({"schema": ram_inputs.SCHEMA, "version": 1, "groups": [group]})
    )
    windows = [
        {"component": "a", "start_h": 0, "end_h": 24},
        {"component": "b", "start_h": 48, "end_h": 72},
    ]
    (made.dirs[2] / ram_inputs.MW_FILE).write_text(
        json.dumps({"schema": ram_inputs.SCHEMA, "version": 1, "windows": windows})
    )
    BC.run_fork(
        made.dirs[2],
        made.names[2],
        "r1",
        threading.Event(),
        solve=lambda *a, **k: ("ok", "optimal"),
        read_keys=BC.B.SCENARIO_READ_KEYS,
    )
    ram = _stage(made.dirs[2], "ram")
    assert ram["status"] == "done", ram["record"]
    cc = "1 common-cause group stored, not modelled here"
    mw = "2 maintenance windows stored, not modelled here"
    stored = json.loads((made.dirs[2] / BC.RAM_FILE).read_text())
    assert (stored["common_cause_note"], stored["maintenance_note"]) == (cc, mw)
    assumed = [a["item"] for a in ram["record"]["assumptions"] if a["item"] in (cc, mw)]
    assert assumed == [cc, mw]


def test_dc72_the_ram_stage_adds_no_key_without_windows(made, monkeypatch):
    from services.adequacy import ram_inputs

    _dc17_three_units(monkeypatch)
    (made.dirs[2] / ram_inputs.MW_FILE).write_text(
        json.dumps({"schema": ram_inputs.SCHEMA, "version": 1, "windows": []})
    )
    BC.run_fork(
        made.dirs[2],
        made.names[2],
        "r1",
        threading.Event(),
        solve=lambda *a, **k: ("ok", "optimal"),
        read_keys=BC.B.SCENARIO_READ_KEYS,
    )
    stored = json.loads((made.dirs[2] / BC.RAM_FILE).read_text())
    assert set(stored) == {
        "artefact_id",
        "run_id",
        "target_availability",
        "floor",
        "check",
        "rows",
        "basis_note",
    }


def test_dc17_a_ram_record_without_a_floor_row_says_no_floor_was_held(
    made, monkeypatch
):
    def derates_only(r):
        study_chain.record_stage(
            r.fork_dir,
            "ram",
            network_fingerprint=r.network_fingerprint,
            constraints_out=[
                {
                    "key": "derate",
                    "direction": "derate",
                    "target": "g",
                    "value": 0.9,
                    "source": "RAM run x",
                    "run": "x",
                }
            ],
        )

    monkeypatch.setitem(BC.STAGE_RUNNERS, "ram", derates_only)
    BC.run_fork(
        made.dirs[2],
        made.names[2],
        "r1",
        threading.Event(),
        solve=_solve_stub([]),
        read_keys=BC.B.SCENARIO_READ_KEYS,
    )
    notes = BC.read_result(made.dirs[2])["notes"]
    assert BC.RAM_FLOOR_NONE in notes


def test_dc17_no_ram_record_says_so(tmp_path):
    rows, reason = BC._ram_rows(SimpleNamespace(fork_dir=tmp_path))
    assert (rows, reason) == ([], BC.RAM_NO_RECORD)


def test_dc17_units_with_no_outage_data_are_named_in_plain_words(made, monkeypatch):
    """UX (48) on #2690: the refused floor's actionable cause is one more
    sentence, not a bracketed tail."""
    _dc17_three_units(monkeypatch, q=1.0)
    BC.run_fork(
        made.dirs[2],
        made.names[2],
        "r1",
        threading.Event(),
        solve=_solve_stub([]),
        read_keys=BC.B.SCENARIO_READ_KEYS,
    )
    reason = _stage(made.dirs[2], "ram")["record"]["reason"]
    assert reason.startswith(f"{BC.RAM_NO_FLOOR} There is no outage data for ")
    assert reason.endswith(".") and "(" not in reason


def test_dc17_an_older_ram_skip_reason_reads_as_one_sentence(tmp_path):
    study_chain.record_stage(tmp_path, "ram", status="skipped", reason="no runner yet")
    rows, reason = BC._ram_rows(SimpleNamespace(fork_dir=tmp_path))
    assert (rows, reason) == (
        [],
        "No firm floor is held: the RAM stage was skipped.",
    )


def test_a_planning_cost_notes_that_it_weighted_the_starts(made, monkeypatch):
    """E5-06: the table of a fork with weighted start costs says so, and its
    comparison asks for it; a table without the note gives no cost."""
    _run(made, slots=(1,))
    assert "start_costs" not in BC.read_result(made.dirs[0])
    state = BC.comparison_state(made.dirs[0], made.names[0])
    assert "start_costs" not in state["network"]
    assert _comparison(made)[0]["cost"] is not None

    monkeypatch.setattr(BC, "counts_starts", lambda n: True)
    state = BC.comparison_state(made.dirs[0], made.names[0])
    assert state["network"]["start_costs"] is True
    old = _comparison(made)[0]
    assert (old["cost"], old["reason"]) == (None, OR.START_COSTS_REASON)
    _run(made, slots=(1,), run_id="r2")
    assert BC.read_result(made.dirs[0])["start_costs"] == "weighted"
    assert _comparison(made)[0]["cost"] is not None


def test_a_forks_plan_leaves_only_the_binary_check_out(made):
    """Its check could reach nobody; the method and every solver setting are the fork's."""
    path = made.dirs[0] / "solver_config.json"
    cfg = json.loads(path.read_text()) if path.exists() else {}
    path.write_text(json.dumps({**cfg, "process_uc": "binary", "mip_gap": 0.03}))
    seen = []

    def solve(cfg, n, lock, stop_event, q, state_update, uc_check):
        seen.append((cfg.process_uc, cfg.mip_gap, uc_check))
        return ("ok", "optimal")

    BC.run_fork(
        made.dirs[0],
        made.names[0],
        "r1",
        threading.Event(),
        solve=solve,
        read_keys=BC.B.SCENARIO_READ_KEYS,
    )
    assert seen == [("binary", 0.03, False)]
