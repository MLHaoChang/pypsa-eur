# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""The scenario bundle end to end (DC chain 31): its forks, the shared ledger,
the per-fork overrides, the durable run and the comparison read from the
forks' own records. The acceptance tests come first."""

# ruff: noqa: F811 -- imported shared fixtures.
from __future__ import annotations

import json
import threading
import time
from types import SimpleNamespace

import pytest

from services import chat_tools, project_registry, study_chain
from services import template_marker as tm
from services.study import forks as F
from services.study_chain import bundle as B
from services.study_chain import bundle_chain as BC
from services.study_chain import bundle_run as BR
from tests.test_template_marker import (  # noqa: F401
    baseline,
    dc_marker,
    eh_base,
    write_marker,
)

URL = "/api/projects/Tool Baseline/scenario-bundle"
NAMED = {
    "forks": [
        {"load_growth": 1.0},
        {"load_growth": 1.2},
        {"load_growth": 1.5, "availability_target": 0.99},
    ]
}


def _fork_dirs():
    with chat_tools._acting() as (db, user):
        rows = [
            project_registry.resolve_project(db, user, f"Tool Baseline-future-{i}")
            for i in (1, 2, 3)
        ]
        return [project_registry.project_dir(r) for r in rows]


@pytest.fixture
def made(client, eh_base):
    r = client.post(URL, json=NAMED)
    assert r.status_code == 201, r.text
    return SimpleNamespace(base=eh_base, view=r.json(), dirs=_fork_dirs())


def _run_all(dirs, run_id="r1"):
    for i, d in enumerate(dirs, 1):
        BC.run_fork(
            d,
            f"Tool Baseline-future-{i}",
            run_id,
            threading.Event(),
            read_keys=BC.B.SCENARIO_READ_KEYS,
        )


def _stage(view, slot, stage):
    fork = next(f for f in view["forks"] if f["slot"] == slot)
    return next(s for s in fork["chain"]["stages"] if s["stage"] == stage)


def _edit_base_ledger(base, ledger):
    write_marker(base.dir, {**base.meta, "ledger": ledger})


# ── acceptance ────────────────────────────────────────────────────────────


def test_a_base_ledger_edit_marks_all_three_forks_out_of_date(client, made):
    _run_all(made.dirs)
    before = client.get(URL).json()
    assert [_stage(before, s, "planning")["status"] for s in (1, 2, 3)] == ["done"] * 3
    _edit_base_ledger(
        made.base, [{"item": "scr_min", "value": 4.0, "source": "template"}]
    )
    after = client.get(URL).json()
    for slot in (1, 2, 3):
        inputs = _stage(after, slot, "inputs")
        assert inputs["status"] == "out_of_date"
        assert "ledger:item:scr_min" in inputs["stale_because"]
        assert _stage(after, slot, "planning")["status"] == "out_of_date"
    assert after["comparison"]["judged"] == 0


def test_a_forks_override_survives_a_base_edit_of_the_same_key(client, made):
    _edit_base_ledger(
        made.base,
        [
            {"item": "scr_min", "value": 3.0, "source": "template"},
            {"key": "scenario/load_growth", "value": 1.0, "source": "template"},
        ],
    )
    _run_all(made.dirs)
    _edit_base_ledger(
        made.base,
        [
            {"item": "scr_min", "value": 3.0, "source": "template"},
            {"key": "scenario/load_growth", "value": 2.0, "source": "template"},
        ],
    )
    view = client.get(URL).json()
    # Every fork overrides load_growth, so none follows the base's new value.
    assert [_stage(view, s, "inputs")["status"] for s in (1, 2, 3)] == ["done"] * 3
    for d, want in zip(made.dirs, (1.0, 1.2, 1.5)):
        ledger, _ = study_chain._ledger(d)
        [row] = [r for r in ledger if r.get("key") == "scenario/load_growth"]
        assert row["value"] == want
        assert (
            json.loads((d / "metadata.json").read_text())["scenario_overrides"][
                "load_growth"
            ]
            == want
        )


def test_the_comparison_reads_each_forks_own_record(client, made):
    _run_all(made.dirs)
    view = client.get(URL).json()
    totals = []
    for d in made.dirs:
        rec = study_chain.chain_state(d)["stages"][4]["record"]
        [art] = rec["artefacts"]
        table = json.loads((d / BC.RESULT_FILE).read_text())
        assert art["id"] == table["artefact_id"] == "scenario_bundle_result.json#r1"
        totals.append(table["lifecycle_cost"]["total"])
    assert len(set(totals)) == 3  # load ×1.0, ×1.2 and ×1.5 cost differently
    rows = view["comparison"]["rows"]
    assert [r["cost"] for r in sorted(rows, key=lambda r: r["option_id"])] == totals
    assert [r["option_id"] for r in rows] == ["future-1", "future-2", "future-3"]
    assert view["comparison"]["judged"] == 3
    # The base has no planning record of its own: the figures are the forks'.
    assert study_chain.chain_state(made.base.dir)["stages"][4]["status"] == "not_run"


def _edit_saved_fork(slot):
    """Edit a closed fork's saved network the way the app saves it."""
    from routers import projects
    from services import ic_sensitivity as ics

    d, name = _fork_dirs()[slot - 1], f"Tool Baseline-future-{slot}"
    ctx = ics._load_saved(str(d), name)
    n = ctx.network
    load = n.loads.index[0]
    if load in n.loads_t.p_set.columns:
        n.loads_t.p_set[load] = n.loads_t.p_set[load] * 2
    else:
        n.loads.loc[load, "p_set"] = n.loads.at[load, "p_set"] * 2 + 1.0
    projects._save_context(ctx, name, storage_dir=d)


def test_an_edited_and_closed_fork_is_listed_unranked_with_its_reason(client, made):
    _run_all(made.dirs)
    _edit_saved_fork(2)
    view = client.get(URL).json()
    planning = _stage(view, 2, "planning")
    assert (planning["status"], planning["freshness"]) == ("out_of_date", "stale")
    assert "network" in planning["stale_because"]
    comparison = view["comparison"]
    assert comparison["judged"] == 2
    assert [(r["option_id"], r["rank"] is not None) for r in comparison["rows"]][
        -1
    ] == ("future-2", False)
    [row] = [r for r in comparison["rows"] if r["option_id"] == "future-2"]
    assert row["cost"] is None
    assert row["reason"] == "no lifecycle cost: the planning stage is out of date"
    assert set(row) >= {"skipped_stages", "judged_on"}


# ── forks and the shared ledger ───────────────────────────────────────────


def test_a_fork_reads_the_base_ledger_through_its_parent(client, made):
    for d in made.dirs:
        assert not (d / tm.MARKER_FILE).exists()
        assert tm.resolve(d) == tm.Marker(tm.BASE, made.base.dir / tm.MARKER_FILE)
        meta = json.loads((d / "metadata.json").read_text())
        assert meta["owner_bundle_base"] == made.base.id
        assert "owner_base_project" not in meta


def test_a_fork_whose_owner_key_names_another_base_reads_no_marker(client, made):
    d = made.dirs[0]
    meta = json.loads((d / "metadata.json").read_text())
    meta["owner_bundle_base"] = "00000000-0000-0000-0000-000000000000"
    (d / "metadata.json").write_text(json.dumps(meta))
    assert tm.resolve(d).state == tm.NONE


def test_a_study_fork_of_the_same_base_still_reads_no_marker(client, made):
    d = made.dirs[0]
    meta = json.loads((d / "metadata.json").read_text())
    meta.pop("owner_bundle_base")
    meta["owner_base_project"] = made.base.id
    (d / "metadata.json").write_text(json.dumps(meta))
    assert tm.resolve(d).state == tm.NONE


def test_forks_are_listed_as_bundle_children(client, made):
    rows = {p["name"]: p for p in client.get("/api/projects/").json()}
    for i in (1, 2, 3):
        row = rows[f"Tool Baseline-future-{i}"]
        assert row["bundle_owned"] is True
        assert row["owner_bundle_id"] == made.view["bundle"]["bundle_id"]
        assert row["parent_project"] == "Tool Baseline"
        assert row["study_owned"] is False
    assert rows["Tool Baseline"]["bundle_owned"] is False


def test_skipped_stages_say_no_runner_and_later_stages_stay_not_run(client, made):
    _run_all(made.dirs[:1])
    stages = {s["stage"]: s for s in study_chain.chain_state(made.dirs[0])["stages"]}
    for name in ("load", "time_base"):
        assert stages[name]["status"] == "skipped"
        assert stages[name]["record"]["reason"] == "no runner yet"
    # RAM has a runner (DC chain 17); with no availability target it skips.
    from services.study_chain import bundle_chain as BC

    assert stages["ram"]["status"] == "skipped"
    assert stages["ram"]["record"]["reason"] == BC.RAM_NO_TARGET
    for name in ("dispatch", "dynamics", "report"):
        assert stages[name]["status"] == "not_run"


def test_opening_a_fork_after_its_run_reads_fresh(client, made):
    _run_all(made.dirs[:1])
    r = client.get("/api/projects/Tool Baseline-future-1")  # opens it
    assert r.status_code == 200, r.text
    chain = client.get("/api/projects/Tool Baseline-future-1/study-chain").json()
    planning = next(s for s in chain["stages"] if s["stage"] == "planning")
    assert (planning["status"], planning["freshness"]) == ("done", "fresh")


# ── overrides ─────────────────────────────────────────────────────────────


def test_changing_one_override_marks_only_that_fork_out_of_date(client, made):
    _run_all(made.dirs)
    r = client.patch(f"{URL}/forks/2", json={"overrides": {"load_growth": 1.3}})
    assert r.status_code == 200, r.text
    view = r.json()
    assert [_stage(view, s, "inputs")["status"] for s in (1, 2, 3)] == [
        "done",
        "out_of_date",
        "done",
    ]


def test_an_unchanged_override_is_no_change(client, made):
    _run_all(made.dirs)
    meta = made.dirs[1] / "metadata.json"
    stamp = meta.stat().st_mtime_ns
    r = client.patch(f"{URL}/forks/2", json={"overrides": {"load_growth": 1.2}})
    assert r.status_code == 200, r.text
    assert meta.stat().st_mtime_ns == stamp
    assert _stage(r.json(), 2, "inputs")["status"] == "done"


@pytest.mark.parametrize(
    "body,kind",
    [
        ({"overrides": {"load_growth": 9}}, "scenario_overrides_invalid"),
        ({"overrides": {"carbon": 1}}, "scenario_overrides_invalid"),
        ({"overrides": {"load_growth": 1.0}}, "scenario_bundle_forks_not_distinct"),
        ({"overrides": {}, "x": 1}, "scenario_bundle_body_invalid"),
    ],
)
def test_an_override_edit_gets_the_create_bounds(client, made, body, kind):
    r = client.patch(f"{URL}/forks/2", json=body)
    assert r.status_code == 422
    assert r.json()["detail"]["error_kind"] == kind


def test_an_unreadable_fork_override_block_is_a_named_problem(client, made):
    meta = json.loads((made.dirs[0] / "metadata.json").read_text())
    meta["scenario_overrides"] = {"load_growth": "lots"}
    (made.dirs[0] / "metadata.json").write_text(json.dumps(meta))
    chain = study_chain.chain_state(made.dirs[0])
    assert chain["ledger"] == {
        "compared": False,
        "note": "the scenario overrides cannot be read: load_growth must be a finite number",
    }


# ── lifecycle ─────────────────────────────────────────────────────────────


def test_a_second_create_is_refused(client, made):
    r = client.post(URL, json=NAMED)
    assert (r.status_code, r.json()["detail"]["error_kind"]) == (
        409,
        "scenario_bundle_exists",
    )
    assert (
        r.json()["detail"]["message"]
        == "This project already has its three futures. Delete them first."
    )


def test_two_concurrent_creates_make_one_bundle(client, eh_base):
    out = []

    def go():
        out.append(client.post(URL, json=NAMED).status_code)

    threads = [threading.Thread(target=go) for _ in range(2)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert sorted(out) == [201, 409]
    idx = json.loads((eh_base.dir / "metadata.json").read_text())["scenario_bundle"]
    assert idx["status"] == "ready" and len(idx["forks"]) == 3


def test_an_unreadable_index_is_never_read_as_no_bundle(client, eh_base):
    meta = json.loads((eh_base.dir / "metadata.json").read_text())
    meta["scenario_bundle"] = {"schema_version": 7}
    (eh_base.dir / "metadata.json").write_text(json.dumps(meta))
    assert (
        client.get(URL).json()["problem"]
        == "the scenario bundle index has schema version 7"
    )
    r = client.post(URL, json=NAMED)
    assert (r.status_code, r.json()["detail"]["error_kind"]) == (
        409,
        "scenario_bundle_unreadable",
    )


def test_a_failed_create_leaves_no_fork_and_no_claim(client, eh_base, monkeypatch):
    real, calls = F.create_bundle_fork, []

    def flaky(*a, **kw):
        calls.append(1)
        if len(calls) == 3:
            raise RuntimeError("disk full")
        return real(*a, **kw)

    monkeypatch.setattr(F, "create_bundle_fork", flaky)
    with pytest.raises(RuntimeError):
        client.post(URL, json=NAMED)
    assert (
        json.loads((eh_base.dir / "metadata.json").read_text()).get("scenario_bundle")
        is None
    )
    names = [p["name"] for p in client.get("/api/projects/").json()]
    assert not [n for n in names if "-future-" in n]


def test_deleting_the_base_with_forks_is_refused_by_name(client, made):
    r = client.delete("/api/projects/Tool Baseline")
    assert r.status_code == 409
    assert r.json()["detail"]["error_kind"] == "descendants_exist"
    assert "Tool Baseline-future-1" in r.json()["detail"]["descendants"]


def test_deleting_a_fork_removes_it_from_the_index(client, made):
    r = client.delete("/api/projects/Tool Baseline-future-3")
    assert r.status_code == 200, r.text
    idx = json.loads((made.base.dir / "metadata.json").read_text())["scenario_bundle"]
    assert [f["slot"] for f in idx["forks"]] == [1, 2]


def test_deleting_the_bundle_deletes_its_forks(client, made):
    r = client.delete(URL)
    assert r.status_code == 200, r.text
    assert r.json() == {"deleted": [f"Tool Baseline-future-{i}" for i in (1, 2, 3)]}
    assert client.get(URL).json()["bundle"] is None


def test_the_save_of_a_fork_and_of_the_base_keep_their_bundle_keys(client, made):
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
    r = client.post("/api/projects/Tool Baseline")  # saves the open base
    assert r.status_code == 200, r.text
    assert "scenario_bundle" in json.loads(
        (made.base.dir / "metadata.json").read_text()
    )
    assert (
        client.get("/api/projects/Tool Baseline-future-2").status_code == 200
    )  # opens it
    assert (
        client.post("/api/projects/Tool Baseline-future-2").status_code == 200
    )  # saves it
    meta = json.loads((made.dirs[1] / "metadata.json").read_text())
    assert meta["scenario_overrides"] == {"load_growth": 1.2}
    assert meta["owner_bundle_base"] == made.base.id


# ── the durable run ───────────────────────────────────────────────────────


def _wait_run(
    client,
    status_in=("done", "done_with_failures", "aborted", "interrupted"),
    timeout=240,
):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        run = (client.get(URL).json()["bundle"] or {}).get("run") or {}
        if run.get("status") in status_in:
            return run
        time.sleep(0.2)
    raise AssertionError(f"the run did not settle: {run}")


def test_the_run_chains_every_fork_on_the_queue(client, made):
    r = client.post(f"{URL}/run")
    assert r.status_code == 200, r.text
    assert r.json()["bundle"]["run"]["status"] == "running"
    again = client.post(f"{URL}/run")
    assert (again.status_code, again.json()["detail"]["error_kind"]) == (
        409,
        "scenario_bundle_running",
    )
    run = _wait_run(client)
    assert (run["status"], run["reason"], run["failed"]) == ("done", None, [])
    assert [run["steps"][s]["status"] for s in ("1", "2", "3")] == ["done"] * 3
    assert client.get(URL).json()["comparison"]["judged"] == 3


def test_a_failing_fork_leaves_the_others_records(client, made, monkeypatch):
    real = BC._run_planning

    def planning(r):
        if r.fork_name.endswith("-2"):
            raise BC.StepRefused("the optimisation found no answer (infeasible)")
        real(r)

    monkeypatch.setitem(BC.STAGE_RUNNERS, "planning", planning)
    client.post(f"{URL}/run")
    run = _wait_run(client)
    assert [run["steps"][s]["status"] for s in ("1", "2", "3")] == [
        "done",
        "failed",
        "done",
    ]
    assert (
        run["steps"]["2"]["reason"] == "the optimisation found no answer (infeasible)"
    )
    assert (run["status"], run["reason"]) == (
        "done_with_failures",
        "futures 2 did not finish",
    )
    view = client.get(URL).json()
    assert [_stage(view, s, "planning")["status"] for s in (1, 2, 3)] == [
        "done",
        "failed",
        "done",
    ]


def test_a_stop_mid_chain_stops_the_run(client, made, monkeypatch):
    gate = threading.Event()
    real = BC._run_planning

    def slow(r):
        gate.set()
        while not r.stop_event.is_set():
            time.sleep(0.05)
        raise BC.StepAborted()

    monkeypatch.setitem(BC.STAGE_RUNNERS, "planning", slow)
    client.post(f"{URL}/run")
    assert gate.wait(60)
    r = client.post(f"{URL}/abort")
    assert r.status_code == 200
    run = _wait_run(client)
    assert (run["status"], run["reason"]) == ("aborted", "stopped")
    assert BC._run_planning is real


def test_a_gone_job_settles_the_run_on_the_next_read(client, made, monkeypatch):
    from services import solve_queue as sq

    monkeypatch.setattr(
        BR,
        "_enqueue",
        lambda fork, **kw: (
            SimpleNamespace(
                id="00000000-0000-0000-0000-00000000abcd",
                kind="scenario_bundle",
                status="queued",
            ),
            True,
        ),
    )
    client.post(f"{URL}/run")
    monkeypatch.setattr(sq.solve_queue, "get_job", lambda _id: None)
    run = client.get(URL).json()["bundle"]["run"]
    assert (run["status"], run["reason"]) == (
        "interrupted",
        "the fork's run-queue job was stopped or the app restarted",
    )


def test_an_interrupted_job_names_the_restart(client, made, monkeypatch):
    from services import solve_queue as sq

    monkeypatch.setattr(
        BR,
        "_enqueue",
        lambda fork, **kw: (
            SimpleNamespace(
                id="00000000-0000-0000-0000-00000000abcd",
                kind="scenario_bundle",
                status="queued",
            ),
            True,
        ),
    )
    client.post(f"{URL}/run")
    monkeypatch.setattr(
        sq.solve_queue, "get_job", lambda _id: {"status": "interrupted"}
    )
    run = client.get(URL).json()["bundle"]["run"]
    assert (run["status"], run["reason"]) == (
        "interrupted",
        "the app restarted while the bundle ran",
    )


def _job(made, slot, run_id):
    return SimpleNamespace(
        solver_config_json=json.dumps(
            {"run_id": run_id, "base_dir": str(made.base.dir), "slot": slot}
        ),
        storage_dir=str(made.dirs[slot - 1]),
        project_id=f"Tool Baseline-future-{slot}",
        enqueued_by_user_id=None,
        id="j",
    )


def _running(made, slot=1):
    def change(idx):
        idx["run"] = {
            "run_id": "r9",
            "status": "running",
            "slot": slot,
            "job_id": None,
            "reason": None,
            "steps": {
                "1": {"status": "done"},
                "2": {"status": "queued"},
                "3": {"status": "queued"},
            },
        }

    BR._update(made.base.dir, made.view["bundle"]["bundle_id"], change)


def test_the_chain_queues_the_next_fork_on_terminal(client, made, monkeypatch):
    queued = []
    monkeypatch.setattr(
        BR,
        "_enqueue",
        lambda fork, **kw: (
            queued.append(fork["slot"])
            or SimpleNamespace(id="00000000-0000-0000-0000-000000000002"),
            True,
        ),
    )
    _running(made, 1)
    BR.chain(_job(made, 1, "r9"))
    assert queued == [2]
    run = BR.read(made.base.dir)["run"]
    assert (run["slot"], run["job_id"]) == (2, "00000000-0000-0000-0000-000000000002")


def test_a_failed_next_enqueue_stops_the_run(client, made, monkeypatch):
    monkeypatch.setattr(
        BR, "_enqueue", lambda fork, **kw: (SimpleNamespace(id="x"), False)
    )
    _running(made, 1)
    BR.chain(_job(made, 1, "r9"))
    run = BR.read(made.base.dir)["run"]
    assert (run["status"], run["reason"]) == (
        "aborted",
        "another job of 'Tool Baseline-future-2' was queued while the bundle ran",
    )


def test_a_chain_that_raises_stops_the_run(client, made):
    _running(made, 1)
    BR.chain_failed(_job(made, 1, "r9"))
    run = BR.read(made.base.dir)["run"]
    assert (run["status"], run["reason"]) == (
        "aborted",
        "the next fork could not be queued",
    )


def test_a_cancelled_job_stops_the_run(client, made):
    _running(made, 1)
    BR.job_cancelled(_job(made, 1, "r9"))
    run = BR.read(made.base.dir)["run"]
    assert (run["status"], run["reason"]) == (
        "aborted",
        "the fork's run-queue job was stopped or the app restarted",
    )


def test_a_fork_deleted_mid_run_is_failed_by_name_and_the_run_goes_on(
    client, made, monkeypatch
):
    queued = []
    monkeypatch.setattr(
        BR,
        "_enqueue",
        lambda fork, **kw: (
            queued.append(fork["slot"])
            or SimpleNamespace(id="00000000-0000-0000-0000-000000000003"),
            True,
        ),
    )
    _running(made, 1)
    with chat_tools._acting() as (db, user):
        row = project_registry.resolve_project(db, user, "Tool Baseline-future-2")
        project_registry.delete_project_row(db, row)
    BR.chain(_job(made, 1, "r9"))
    run = BR.read(made.base.dir)["run"]
    assert run["steps"]["2"] == {
        "status": "failed",
        "error_kind": "fork_deleted",
        "reason": "the fork 'Tool Baseline-future-2' was deleted",
    }
    assert queued == [3]


def test_the_last_fork_finishes_the_run(client, made):
    _running(made, 3)
    BR.chain(_job(made, 3, "r9"))
    run = BR.read(made.base.dir)["run"]
    assert (run["status"], run["reason"]) == (
        "done_with_failures",
        "futures 2, 3 did not finish",
    )
    assert [f["slot"] for f in run["failed"]] == [2, 3]


JOB_1 = "00000000-0000-0000-0000-000000000001"
JOB_2 = "00000000-0000-0000-0000-000000000002"


def _queued(_id):
    return {"status": "queued"}


def test_a_read_while_the_run_starts_never_stops_it(client, made, monkeypatch):
    """GK B 1: a GET between the run's record and its job's id settles
    nothing; the run keeps its job."""
    from services import solve_queue as sq

    reads = []

    def enqueue(fork, **kw):
        t = threading.Thread(target=lambda: reads.append(client.get(URL).status_code))
        t.start()
        t.join(30)
        return SimpleNamespace(id=JOB_1, kind="scenario_bundle", status="queued"), True

    monkeypatch.setattr(BR, "_enqueue", enqueue)
    monkeypatch.setattr(sq.solve_queue, "get_job", _queued)
    r = client.post(f"{URL}/run")
    assert r.status_code == 200, r.text
    assert reads == [200]
    run = BR.read(made.base.dir)["run"]
    assert (run["status"], run["job_id"], run["reason"]) == ("running", JOB_1, None)


def test_a_chain_never_moves_a_run_that_replaced_its_own(client, made, monkeypatch):
    """A stop and a new start while the chain queues the next fork: the new
    run keeps its slot and job."""
    bid = made.view["bundle"]["bundle_id"]

    def enqueue(fork, **kw):
        def replaced(i):
            i["run"] = {**i["run"], "run_id": "r10", "slot": 1, "job_id": "new"}

        BR._update(made.base.dir, bid, replaced)
        return SimpleNamespace(id=JOB_2), True

    monkeypatch.setattr(BR, "_enqueue", enqueue)
    _running(made, 1)
    BR.chain(_job(made, 1, "r9"))
    run = BR.read(made.base.dir)["run"]
    assert (run["run_id"], run["slot"], run["job_id"]) == ("r10", 1, "new")


def test_the_next_forks_slot_is_written_before_it_is_queued(client, made, monkeypatch):
    """Another dispatcher may run the next fork's job before the chain
    returns: the run must already name its slot."""
    seen = []

    def enqueue(fork, **kw):
        seen.append(BR.read(made.base.dir)["run"]["slot"])
        return SimpleNamespace(id=JOB_2), True

    monkeypatch.setattr(BR, "_enqueue", enqueue)
    _running(made, 1)
    BR.chain(_job(made, 1, "r9"))
    assert seen == [2]
    assert BR.read(made.base.dir)["run"]["job_id"] == JOB_2


def test_a_run_whose_chain_could_not_run_is_stopped_on_the_next_read(
    client, made, monkeypatch
):
    """RUN-NEVER-ORPHANED-1: the job is terminal, `chain` and `chain_failed`
    both raised, so nothing will queue the next fork."""
    from services import solve_queue as sq

    bid = made.view["bundle"]["bundle_id"]
    _running(made, 1)
    BR._update(made.base.dir, bid, lambda i: i["run"].__setitem__("job_id", JOB_1))
    monkeypatch.setattr(sq.solve_queue, "get_job", lambda _id: {"status": "completed"})
    job = _job(made, 1, "r9")
    job.id = JOB_1
    BR.chain_pending(job)
    # Before the chain has had its turn the run is left to it.
    assert client.get(URL).json()["bundle"]["run"]["status"] == "running"

    def busy(fork, **kw):
        raise TimeoutError("project metadata busy")

    monkeypatch.setattr(BR, "_enqueue", busy)
    with pytest.raises(TimeoutError):
        BR.chain(job)
    run = client.get(URL).json()["bundle"]["run"]
    assert (run["status"], run["reason"]) == (
        "aborted",
        "the next fork could not be queued",
    )


def test_an_interrupted_run_fails_the_forks_running_stage(client, made, monkeypatch):
    """GK A C5: after a restart the fork does not read running for ever."""
    from services import solve_queue as sq

    _running(made, 2)
    study_chain.mark_attempt(made.dirs[1], "planning", "running")
    monkeypatch.setattr(sq.solve_queue, "get_job", lambda _id: None)
    assert client.get(URL).json()["bundle"]["run"]["status"] == "interrupted"
    [planning] = [
        s
        for s in study_chain.chain_state(made.dirs[1])["stages"]
        if s["stage"] == "planning"
    ]
    assert (planning["attempt"]["status"], planning["attempt"]["reason"]) == (
        "failed",
        "interrupted",
    )


def test_a_read_of_a_live_run_writes_nothing(client, made, monkeypatch):
    """C9: a GET settles only a run whose job is gone."""
    from services import solve_queue as sq

    bid = made.view["bundle"]["bundle_id"]
    _running(made, 1)
    BR._update(made.base.dir, bid, lambda i: i["run"].__setitem__("job_id", JOB_1))
    monkeypatch.setattr(sq.solve_queue, "get_job", _queued)
    meta = made.base.dir / "metadata.json"
    stamp = meta.stat().st_mtime_ns
    assert client.get(URL).json()["bundle"]["run"]["status"] == "running"
    assert meta.stat().st_mtime_ns == stamp


def test_deleting_a_fork_mid_run_fails_its_step_by_name(client, made, monkeypatch):
    """GK B 1, through the project delete route and its hook."""
    _running(made, 1)
    r = client.delete("/api/projects/Tool Baseline-future-3")
    assert r.status_code == 200, r.text
    run = BR.read(made.base.dir)["run"]
    assert run["status"] == "running"
    assert run["steps"]["3"] == {
        "status": "failed",
        "error_kind": "fork_deleted",
        "reason": "the fork 'Tool Baseline-future-3' was deleted",
    }
    queued = []
    monkeypatch.setattr(
        BR,
        "_enqueue",
        lambda fork, **kw: (
            queued.append(fork["slot"]) or SimpleNamespace(id=JOB_2),
            True,
        ),
    )
    BR.chain(_job(made, 1, "r9"))
    assert queued == [2]
    BR._set_step(
        made.base.dir, made.view["bundle"]["bundle_id"], "r9", 2, status="done"
    )
    BR.chain(_job(made, 2, "r9"))
    run = BR.read(made.base.dir)["run"]
    assert (run["status"], run["reason"]) == (
        "done_with_failures",
        "futures 3 did not finish",
    )
    assert run["failed"] == [
        {
            "slot": 3,
            "status": "failed",
            "error_kind": "fork_deleted",
            "reason": "the fork 'Tool Baseline-future-3' was deleted",
        }
    ]
    # No results for the missing future (GK B d): deleting it took it out
    # of the index, so neither the forks nor the comparison list it.
    view = client.get(URL).json()
    assert [f["slot"] for f in view["forks"]] == [1, 2]
    assert "future-3" not in {r["option_id"] for r in view["comparison"]["rows"]}


def test_a_bundle_delete_and_a_start_never_interleave(client, made, monkeypatch):
    """The not-running check and the fork deletes are one step against a
    concurrent start."""
    real, started = F.delete_bundle_fork, []
    monkeypatch.setattr(
        BR, "_enqueue", lambda fork, **kw: (SimpleNamespace(id=JOB_1), True)
    )

    def delete(*a, **kw):
        if not started:
            t = threading.Thread(
                target=lambda: started.append(client.post(f"{URL}/run").status_code)
            )
            started.append(t)
            t.start()
            t.join(2)
            assert t.is_alive(), "a start ran while the bundle was being deleted"
        return real(*a, **kw)

    monkeypatch.setattr(F, "delete_bundle_fork", delete)
    r = client.delete(URL)
    assert r.status_code == 200, r.text
    started[0].join(30)
    assert started[1:] == [404]


def test_a_job_of_a_superseded_run_does_nothing(client, made):
    _running(made, 1)
    assert BR.run_queued(_job(made, 1, "old"), threading.Event()) == "aborted"
    assert not (made.dirs[0] / BC.RESULT_FILE).exists()


def test_a_non_member_gets_the_same_refusal_for_base_fork_and_unknown(
    made, other_org_client
):
    """Fork access comes from the project ACL, as the base's does (GK B 5):
    another org reads base, fork and an unknown name alike as 404."""
    for name in ("Tool Baseline", "Tool Baseline-future-1", "No Such Project"):
        r = other_org_client.get(f"/api/projects/{name}/scenario-bundle")
        assert r.status_code == 404, (name, r.text)
        r = other_org_client.get(f"/api/projects/{name}/study-chain")
        assert r.status_code == 404, (name, r.text)
    r = other_org_client.post("/api/projects/Tool Baseline/scenario-bundle/run")
    assert r.status_code == 404


def test_a_busy_read_reports_a_gone_job_as_interrupted_and_writes_nothing(
    client, made, monkeypatch
):
    """GK B (c): a GET that cannot take the bundle lock still never shows a
    run whose job is gone as running. It computes `interrupted` and writes
    nothing; the next read that gets the lock persists it."""
    from services import solve_queue as sq

    bid = made.view["bundle"]["bundle_id"]
    _running(made, 1)
    BR._update(made.base.dir, bid, lambda i: i["run"].__setitem__("job_id", JOB_1))
    monkeypatch.setattr(sq.solve_queue, "get_job", lambda _id: None)
    meta = made.base.dir / "metadata.json"
    stamp = meta.stat().st_mtime_ns
    assert BR._LOCK.acquire(timeout=30)
    try:
        run = client.get(URL).json()["bundle"]["run"]
        assert (run["status"], run["reason"]) == ("interrupted", BR._GONE_REASON)
        assert meta.stat().st_mtime_ns == stamp
        assert BR.read(made.base.dir)["run"]["status"] == "running"
    finally:
        BR._LOCK.release()
    run = client.get(URL).json()["bundle"]["run"]
    assert (run["status"], run["reason"]) == ("interrupted", BR._GONE_REASON)
    stored = BR.read(made.base.dir)["run"]
    assert (stored["status"], stored["reason"]) == ("interrupted", BR._GONE_REASON)


def test_a_busy_read_of_a_starting_run_still_says_running(client, made, monkeypatch):
    """A run with no job id yet is a start holding the lock, not a gone job."""
    from services import solve_queue as sq

    _running(made, 1)
    monkeypatch.setattr(sq.solve_queue, "get_job", lambda _id: None)
    assert BR._LOCK.acquire(timeout=30)
    try:
        assert client.get(URL).json()["bundle"]["run"]["status"] == "running"
    finally:
        BR._LOCK.release()


def test_a_step_whose_fork_directory_is_gone_fails_as_fork_deleted(client, made):
    """GK B (d): the fork's folder deleted after its step was queued. The
    step fails by name and the chain ends the run as any failed step does."""
    import shutil

    bid = made.view["bundle"]["bundle_id"]
    _running(made, 3)
    BR._set_step(made.base.dir, bid, "r9", 2, status="done")
    shutil.rmtree(made.dirs[2])
    job = _job(made, 3, "r9")
    assert BR.run_queued(job, threading.Event()) == "failed"
    step = BR.read(made.base.dir)["run"]["steps"]["3"]
    assert (step["status"], step["error_kind"], step["reason"]) == (
        "failed",
        "fork_deleted",
        "the fork 'Tool Baseline-future-3' was deleted",
    )
    BR.chain(job)
    run = BR.read(made.base.dir)["run"]
    assert (run["status"], run["reason"]) == (
        "done_with_failures",
        "futures 3 did not finish",
    )


def test_a_step_whose_fork_row_is_gone_fails_as_fork_deleted(client, made, monkeypatch):
    """GK B (d): the fork's row deleted directly, bypassing the delete route
    and its hook. The step never runs on the orphaned folder; the chain goes
    on to the next fork."""
    queued = []
    monkeypatch.setattr(
        BR,
        "_enqueue",
        lambda fork, **kw: (
            queued.append(fork["slot"]) or SimpleNamespace(id=JOB_2),
            True,
        ),
    )
    _running(made, 2)
    with chat_tools._acting() as (db, user):
        row = project_registry.resolve_project(db, user, "Tool Baseline-future-2")
        project_registry.delete_project_row(db, row)
    job = _job(made, 2, "r9")
    assert BR.run_queued(job, threading.Event()) == "failed"
    assert not (made.dirs[1] / BC.RESULT_FILE).exists()
    step = BR.read(made.base.dir)["run"]["steps"]["2"]
    assert (step["status"], step["error_kind"], step["reason"]) == (
        "failed",
        "fork_deleted",
        "the fork 'Tool Baseline-future-2' was deleted",
    )
    BR.chain(job)
    assert queued == [3]
    assert BR.read(made.base.dir)["run"]["status"] == "running"


# ── GK A (45) asks on d12a81c9 ────────────────────────────────────────────


def test_a_stale_fork_shows_no_old_planning_table(client, made):
    """GK A (45) 1: the fork's raw table carries a cost only while the
    comparison judges that fork current."""
    _run_all(made.dirs)
    before = {f["slot"]: f["result"] for f in client.get(URL).json()["forks"]}
    assert before[2] is not None and before[1] is not None
    _edit_saved_fork(2)
    after = {f["slot"]: f["result"] for f in client.get(URL).json()["forks"]}
    assert after[2] is None
    assert after[1] == before[1]


def test_a_read_of_a_bundle_with_no_record_loads_no_network(client, made, monkeypatch):
    """GK A (45) 2: a polled read of a bundle that has not run probes,
    loads and hashes nothing; once a record exists it judges each fork."""
    judged = []
    real = BC.comparison_state
    monkeypatch.setattr(
        BC, "comparison_state", lambda *a, **kw: judged.append(a[1]) or real(*a, **kw)
    )

    def no_probe(*a, **kw):
        raise AssertionError("probed with no record to judge")

    monkeypatch.setattr(study_chain, "network_probe", no_probe)
    view = client.get(URL).json()
    assert judged == []
    assert _stage(view, 1, "planning")["status"] == "not_run"
    monkeypatch.undo()
    monkeypatch.setattr(
        BC, "comparison_state", lambda *a, **kw: judged.append(a[1]) or real(*a, **kw)
    )
    _run_all(made.dirs)
    client.get(URL)
    assert judged == [f"Tool Baseline-future-{i}" for i in (1, 2, 3)]


def test_a_job_cleared_before_its_chain_ran_does_not_stop_the_run(
    client, made, monkeypatch
):
    """GK A (45) 3: the job is terminal, `clear_finished` dropped it, and
    its `chain` still waits on the bundle lock: a read leaves the run."""
    from services import solve_queue as sq

    bid = made.view["bundle"]["bundle_id"]
    _running(made, 1)
    BR._update(made.base.dir, bid, lambda i: i["run"].__setitem__("job_id", JOB_1))
    job = _job(made, 1, "r9")
    job.id = JOB_1
    BR.chain_pending(job)
    monkeypatch.setattr(sq.solve_queue, "get_job", lambda _id: None)
    assert client.get(URL).json()["bundle"]["run"]["status"] == "running"
    monkeypatch.setattr(
        BR,
        "_enqueue",
        lambda fork, **kw: (SimpleNamespace(id=JOB_2), True),
    )
    BR.chain(job)
    assert JOB_1 not in BR._PENDING
    monkeypatch.setattr(
        sq.solve_queue,
        "get_job",
        lambda _id: _queued(_id) if str(_id) == JOB_2 else None,
    )
    run = client.get(URL).json()["bundle"]["run"]
    assert (run["status"], run["slot"], run["job_id"]) == ("running", 2, JOB_2)


def test_the_queue_marks_the_chain_pending_before_the_job_is_terminal(
    monkeypatch,
):
    """GK A (45) 3: `_finish` (after which `clear_finished` may drop the
    job) runs only once the job is marked chain-pending."""
    from services import solve_queue as sq

    job = SimpleNamespace(
        id="00000000-0000-0000-0000-0000000000f1", storage_dir="x", project_id="p"
    )
    seen = []
    monkeypatch.setattr(sq.solve_queue, "_claim", lambda *a: "claimed")
    monkeypatch.setattr(BR, "run_queued", lambda j, ev: "completed")
    monkeypatch.setattr(
        sq.solve_queue,
        "_finish",
        lambda j, status, error=None: seen.append(str(j.id) in BR._PENDING),
    )
    monkeypatch.setattr(BR, "chain", lambda j: BR._PENDING.discard(str(j.id)))
    sq.solve_queue._run_scenario_bundle_job(job)
    assert seen == [True]


def test_an_unreadable_index_on_a_busy_read_is_a_named_problem(
    client, eh_base, monkeypatch
):
    """GK A (45) 4: the timeout fallback reads the index guarded, never a 500."""
    meta = json.loads((eh_base.dir / "metadata.json").read_text())
    meta["scenario_bundle"] = {"schema_version": 7}
    (eh_base.dir / "metadata.json").write_text(json.dumps(meta))

    def busy(*a, **kw):
        raise TimeoutError("project metadata busy")

    monkeypatch.setattr(BR, "settle", busy)
    r = client.get(URL)
    assert (r.status_code, r.json()["problem"]) == (
        200,
        "the scenario bundle index has schema version 7",
    )


# ── GK B (83) asks on 2fadc684 ────────────────────────────────────────────


@pytest.mark.parametrize("state", ["completed", "failed"])
def test_a_terminal_job_whose_chain_never_ran_settles_the_run(
    client, made, monkeypatch, state
):
    """GK B (83) 1: the job finished and the app restarted (or the marks
    were lost) before its chain ran. No pending chain: the run is settled,
    never left running."""
    from services import solve_queue as sq

    bid = made.view["bundle"]["bundle_id"]
    _running(made, 1)
    BR._update(made.base.dir, bid, lambda i: i["run"].__setitem__("job_id", JOB_1))
    monkeypatch.setattr(BR, "_PENDING", set())
    monkeypatch.setattr(sq.solve_queue, "get_job", lambda _id: {"status": state})
    run = client.get(URL).json()["bundle"]["run"]
    assert (run["status"], run["reason"]) == (
        "aborted",
        "the next fork could not be queued",
    )
    assert client.post(f"{URL}/run").status_code != 409


def test_an_override_edit_refuses_an_unreadable_overrides_block(client, made):
    """GK B (83) 3: the fork's own block is unreadable: refused by name and
    left as it is, never overwritten."""
    meta = json.loads((made.dirs[0] / "metadata.json").read_text())
    meta["scenario_overrides"] = {"load_growth": "lots"}
    (made.dirs[0] / "metadata.json").write_text(json.dumps(meta))
    r = client.patch(f"{URL}/forks/1", json={"overrides": {"load_growth": 1.1}})
    assert (r.status_code, r.json()["detail"]["error_kind"]) == (
        409,
        "scenario_bundle_unreadable",
    )
    assert r.json()["detail"]["message"].startswith(
        "the fork 'Tool Baseline-future-1' overrides cannot be read: "
    )
    after = json.loads((made.dirs[0] / "metadata.json").read_text())
    assert after["scenario_overrides"] == {"load_growth": "lots"}


@pytest.mark.parametrize("status", ["queued", "stopped", "failed"])
def test_a_future_not_done_in_the_current_run_is_not_ranked(client, made, status):
    """GK B (83) 5: future 2 has a fresh record from an earlier run, but its
    step in the current run is not done: it is listed with the reason and
    not ranked, and its old table is not shown."""
    _run_all(made.dirs)
    bid = made.view["bundle"]["bundle_id"]

    def change(idx):
        idx["run"] = {
            "run_id": "r2",
            "status": "aborted",
            "slot": 2,
            "job_id": None,
            "reason": None,
            "steps": {
                "1": {"status": "done"},
                "2": {"status": status},
                "3": {"status": "done"},
            },
        }

    BR._update(made.base.dir, bid, change)
    view = client.get(URL).json()
    comparison = view["comparison"]
    assert comparison["judged"] == 2
    [row] = [r for r in comparison["rows"] if r["option_id"] == "future-2"]
    assert (row["cost"], row["rank"], row["reason"]) == (
        None,
        None,
        f"no lifecycle cost: this future is {status} in the current run",
    )
    [fork2] = [f for f in view["forks"] if f["slot"] == 2]
    assert fork2["result"] is None


# ── mutant kills (C10) ──


def _bid(made):
    return made.view["bundle"]["bundle_id"]


def _live(made, monkeypatch, slot=1, state="queued"):
    """A running run on ``slot`` whose job is JOB_1 in ``state``."""
    from services import solve_queue as sq

    _running(made, slot)
    BR._update(
        made.base.dir, _bid(made), lambda i: i["run"].__setitem__("job_id", JOB_1)
    )
    monkeypatch.setattr(sq.solve_queue, "get_job", lambda _id: {"status": state})


def _set_run(made, **values):
    BR._update(made.base.dir, _bid(made), lambda i: i["run"].update(values))


def _kind(r):
    return (r.status_code, r.json()["detail"]["error_kind"])


def _delete_row(name):
    with chat_tools._acting() as (db, user):
        row = project_registry.resolve_project(db, user, name)
        project_registry.delete_project_row(db, row)


def _branch(parent, child):
    with chat_tools._acting() as (db, user):
        row = project_registry.resolve_project(db, user, parent)
        project_registry.create_scenario(db, user, row, child)


def test_c10_fork_descriptions_summarise_their_overrides(client, eh_base):
    r = client.post(
        URL,
        json={"forks": [{}, {"load_growth": 1.2}, NAMED["forks"][2]]},
    )
    assert r.status_code == 201, r.text
    with chat_tools._acting() as (db, user):
        got = [
            project_registry.resolve_project(
                db, user, f"Tool Baseline-future-{i}"
            ).scenario_description
            for i in (1, 2, 3)
        ]
    assert got == [
        "Scenario bundle future 1: the base as it is",
        "Scenario bundle future 2: load ×1.2",
        "Scenario bundle future 3: load ×1.5, availability target 0.99",
    ]


@pytest.mark.parametrize(
    "text,message",
    [
        ("{not json", "the base's metadata cannot be read"),
        ("[]", "the base's metadata is not an object"),
    ],
)
def test_c10_a_create_on_unreadable_base_metadata_is_refused(
    client, eh_base, monkeypatch, text, message
):
    from routers import scenario_bundle as SB

    monkeypatch.setattr(SB.project_meta, "read_key", lambda *a, **kw: None)
    monkeypatch.setattr(B, "member_ids", lambda _d: None)
    (eh_base.dir / "metadata.json").write_text(text)
    r = client.post(URL, json=NAMED)
    assert _kind(r) == (409, "scenario_bundle_unreadable")
    assert r.json()["detail"]["message"] == message
    assert (eh_base.dir / "metadata.json").read_text() == text


def test_c10_an_index_changed_while_made_is_refused_and_kept(
    client, eh_base, monkeypatch
):
    from services import project_meta

    real, calls = F.create_bundle_fork, []

    def swap(*a, **kw):
        calls.append(1)
        if len(calls) == 3:
            project_meta.update_key(
                eh_base.dir, "scenario_bundle", lambda cur: {**cur, "bundle_id": "zzz"}
            )
        return real(*a, **kw)

    monkeypatch.setattr(F, "create_bundle_fork", swap)
    r = client.post(URL, json=NAMED)
    assert _kind(r) == (409, "scenario_bundle_unreadable")
    assert r.json()["detail"]["message"] == (
        "the bundle index was changed while it was made"
    )
    idx = json.loads((eh_base.dir / "metadata.json").read_text())["scenario_bundle"]
    assert idx["bundle_id"] == "zzz"  # another's claim is never dropped
    names = [p["name"] for p in client.get("/api/projects/").json()]
    assert not [n for n in names if "-future-" in n]


def test_c10_a_fork_error_on_create_keeps_its_status(client, eh_base, monkeypatch):
    def refuse(*a, **kw):
        raise F.ForkError("fork_x", "no fork", 422)

    monkeypatch.setattr(F, "create_bundle_fork", refuse)
    r = client.post(URL, json=NAMED)
    assert _kind(r) == (422, "fork_x")
    assert r.json()["detail"]["message"] == "no fork"


def test_c10_routes_on_a_project_with_no_bundle(client, eh_base):
    assert _kind(client.delete(URL)) == (404, "scenario_bundle_missing")
    r = client.patch(f"{URL}/forks/1", json={"overrides": {"load_growth": 1.1}})
    assert _kind(r) == (404, "scenario_bundle_missing")
    assert _kind(client.post(f"{URL}/run")) == (404, "scenario_bundle_missing")
    # Shown as written (toast and chat): sentences, in the screen's word for the bundle.
    assert client.post(f"{URL}/run").json()["detail"]["message"] == (
        "The three futures have not been made for this project yet."
    )
    r = client.post(f"{URL}/abort")
    assert (r.status_code, r.json()["bundle"]) == (200, None)
    assert BR._LOCK.acquire(timeout=30)
    try:
        r = client.get(URL)  # the busy read (peek) of no bundle
    finally:
        BR._LOCK.release()
    assert (r.status_code, r.json()["bundle"]) == (200, None)


def test_c10_a_gone_base_row_is_404(client, made, monkeypatch):
    import uuid

    from routers import scenario_bundle as SB

    monkeypatch.setattr(
        SB, "uuid", SimpleNamespace(UUID=lambda _s: uuid.UUID(int=12345))
    )
    r = client.post(f"{URL}/run")
    assert r.status_code == 404
    assert r.json()["detail"] == "Project 'Tool Baseline' not found"


def test_c10_writes_are_refused_while_the_bundle_runs(client, made, monkeypatch):
    _live(made, monkeypatch)
    assert _kind(client.delete(URL)) == (409, "scenario_bundle_running")
    r = client.patch(f"{URL}/forks/2", json={"overrides": {"load_growth": 1.3}})
    assert _kind(r) == (409, "scenario_bundle_running")
    assert BR.read(made.base.dir)["forks"][1]["overrides"] == {"load_growth": 1.2}
    assert all(d.is_dir() for d in made.dirs)


def test_c10_an_override_edit_of_an_unknown_slot_or_gone_fork(client, made):
    r = client.patch(f"{URL}/forks/7", json={"overrides": {"load_growth": 1.3}})
    assert _kind(r) == (404, "scenario_bundle_fork_missing")
    assert r.json()["detail"]["message"] == "the bundle has no future 7"
    _delete_row("Tool Baseline-future-2")
    r = client.patch(f"{URL}/forks/2", json={"overrides": {"load_growth": 1.3}})
    assert _kind(r) == (409, "scenario_bundle_fork_missing")
    assert r.json()["detail"]["message"] == "the fork 'Tool Baseline-future-2' is gone"
    assert BR.read(made.base.dir)["forks"][1]["overrides"] == {"load_growth": 1.2}


def test_c10_a_patch_body_without_overrides_is_invalid(client, made):
    r = client.patch(f"{URL}/forks/2", json={})
    assert _kind(r) == (422, "scenario_bundle_body_invalid")


def test_c10_an_override_edit_writes_only_its_own_slot_in_the_index(client, made):
    r = client.patch(f"{URL}/forks/2", json={"overrides": {"load_growth": 1.3}})
    assert r.status_code == 200, r.text
    assert [f["overrides"] for f in BR.read(made.base.dir)["forks"]] == [
        {"load_growth": 1.0},
        {"load_growth": 1.3},
        {"load_growth": 1.5, "availability_target": 0.99},
    ]


def test_c10_an_edit_equal_to_the_index_still_fixes_the_forks_own_block(client, made):
    from services import project_meta

    project_meta.update_key(
        made.dirs[1], "scenario_overrides", lambda _c: {"load_growth": 1.25}
    )
    r = client.patch(f"{URL}/forks/2", json={"overrides": {"load_growth": 1.2}})
    assert r.status_code == 200, r.text
    meta = json.loads((made.dirs[1] / "metadata.json").read_text())
    assert meta["scenario_overrides"] == {"load_growth": 1.2}


def test_c10_an_edit_equal_to_the_forks_own_block_still_fixes_the_index(client, made):
    def change(i):
        i["forks"][1]["overrides"] = {"load_growth": 1.25}

    BR._update(made.base.dir, _bid(made), change)
    r = client.patch(f"{URL}/forks/2", json={"overrides": {"load_growth": 1.2}})
    assert r.status_code == 200, r.text
    assert BR.read(made.base.dir)["forks"][1]["overrides"] == {"load_growth": 1.2}


def test_c10_the_view_shows_the_forks_own_overrides_and_whether_it_exists(client, made):
    from services import project_meta

    project_meta.update_key(
        made.dirs[0], "scenario_overrides", lambda _c: {"load_growth": 1.05}
    )
    meta = json.loads((made.dirs[2] / "metadata.json").read_text())
    meta["scenario_overrides"] = {"load_growth": "lots"}
    (made.dirs[2] / "metadata.json").write_text(json.dumps(meta))
    _delete_row("Tool Baseline-future-2")
    r = client.get(URL)
    assert r.status_code == 200, r.text
    forks = {f["slot"]: f for f in r.json()["forks"]}
    assert [forks[s]["exists"] for s in (1, 2, 3)] == [True, False, True]
    assert forks[1]["overrides"] == {"load_growth": 1.05}
    # Unreadable: the index's block is shown, with the problem.
    assert forks[3]["overrides"] == {"load_growth": 1.5, "availability_target": 0.99}
    assert forks[3]["overrides_problem"]
    assert forks[2]["chain"] is None


def test_c10_a_bundle_delete_refused_by_a_fork_keeps_the_index(client, made):
    _branch("Tool Baseline-future-2", "Branch of future 2")
    r = client.delete(URL)
    assert _kind(r) == (409, "fork_has_children")
    assert BR.read(made.base.dir)["bundle_id"] == _bid(made)


def test_c10_a_start_refuses_a_bundle_not_ready(client, made):
    BR._update(made.base.dir, _bid(made), lambda i: i.__setitem__("status", "creating"))
    assert _kind(client.post(f"{URL}/run")) == (409, "scenario_bundle_not_ready")
    assert BR.read(made.base.dir).get("run") is None


def test_c10_a_start_with_a_gone_fork_names_it(client, made, monkeypatch):
    queued = []
    monkeypatch.setattr(
        BR,
        "_enqueue",
        lambda fork, **kw: (queued.append(fork) or SimpleNamespace(id=JOB_1), True),
    )
    _delete_row("Tool Baseline-future-2")
    r = client.post(f"{URL}/run")
    assert _kind(r) == (409, "scenario_bundle_fork_missing")
    assert r.json()["detail"]["message"] == (
        "the bundle's forks are gone: Tool Baseline-future-2; "
        "delete the bundle and make it again"
    )
    BR._update(made.base.dir, _bid(made), lambda i: i.__setitem__("forks", []))
    r = client.post(f"{URL}/run")
    assert _kind(r) == (409, "scenario_bundle_fork_missing")
    assert r.json()["detail"]["message"] == (
        "the bundle's forks are gone: all; delete the bundle and make it again"
    )
    assert queued == []


def test_c10_a_start_whose_fork_is_busy_restores_the_run(client, made, monkeypatch):
    monkeypatch.setattr(
        BR,
        "_enqueue",
        lambda fork, **kw: (
            SimpleNamespace(id=JOB_1, kind="solve", status="queued"),
            False,
        ),
    )
    r = client.post(f"{URL}/run")
    assert _kind(r) == (409, "scenario_bundle_fork_busy")
    assert r.json()["detail"]["message"] == (
        "'Tool Baseline-future-1' already has a solve job queued; "
        "wait for it or stop it"
    )
    assert BR.read(made.base.dir).get("run") is None


def test_c10_a_start_whose_enqueue_is_busy_is_409_and_restores_the_run(
    client, made, monkeypatch
):
    def busy(fork, **kw):
        raise TimeoutError("project metadata busy")

    monkeypatch.setattr(BR, "_enqueue", busy)
    r = client.post(f"{URL}/run")
    assert _kind(r) == (409, "project_metadata_busy")
    assert BR.read(made.base.dir).get("run") is None


def test_c10_the_run_record_is_whole_when_its_first_job_is_queued(
    client, made, monkeypatch
):
    seen = []

    def enqueue(fork, **kw):
        seen.append(dict(BR.read(made.base.dir)["run"]))
        return SimpleNamespace(id=JOB_1, kind="scenario_bundle", status="queued"), True

    monkeypatch.setattr(BR, "_enqueue", enqueue)
    from services import solve_queue as sq

    monkeypatch.setattr(sq.solve_queue, "get_job", _queued)
    assert client.post(f"{URL}/run").status_code == 200
    [run] = seen
    assert isinstance(run["started_at"], str) and run["started_at"]
    assert ("job_id" in run, run["job_id"], run["slot"]) == (True, None, 1)
    assert run["steps"] == {s: {"status": "queued"} for s in ("1", "2", "3")}


def test_c10_a_stop_aborts_the_job_and_stops_only_open_steps(client, made, monkeypatch):
    from services import solve_queue as sq

    _live(made, monkeypatch, slot=2)
    aborted = []
    monkeypatch.setattr(sq.solve_queue, "abort", lambda jid: aborted.append(str(jid)))
    r = client.post(f"{URL}/abort")
    assert r.status_code == 200, r.text
    assert aborted == [JOB_1]
    run = BR.read(made.base.dir)["run"]
    assert (run["status"], run["reason"]) == ("aborted", "stopped")
    assert [run["steps"][s]["status"] for s in ("1", "2", "3")] == [
        "done",
        "stopped",
        "stopped",
    ]


def test_c10_a_stop_of_a_run_with_no_job_yet_or_no_run(client, made, monkeypatch):
    from services import solve_queue as sq

    aborted = []
    monkeypatch.setattr(sq.solve_queue, "abort", lambda jid: aborted.append(jid))
    r = client.post(f"{URL}/abort")  # no run
    assert (r.status_code, r.json()["bundle"].get("run")) == (200, None)
    _running(made, 1)  # job_id None: a start that died before its job
    r = client.post(f"{URL}/abort")
    assert r.status_code == 200, r.text
    assert BR.read(made.base.dir)["run"]["status"] == "aborted"
    assert aborted == []


def test_c10_an_aborted_job_stops_the_run_and_leaves_its_stages(
    client, made, monkeypatch
):
    _live(made, monkeypatch, slot=1, state="aborted")
    study_chain.mark_attempt(made.dirs[0], "planning", "running")
    run = client.get(URL).json()["bundle"]["run"]
    assert (run["status"], run["reason"]) == ("aborted", BR._GONE_REASON)
    [planning] = [
        s
        for s in study_chain.chain_state(made.dirs[0])["stages"]
        if s["stage"] == "planning"
    ]
    assert planning["attempt"]["status"] == "running"


def test_c10_a_settle_whose_stop_wrote_nothing_reads_the_index(
    client, made, monkeypatch
):
    real = BR._stop
    monkeypatch.setattr(BR, "_stop", lambda *a, **kw: real(*a, **kw) and None)
    _live(made, monkeypatch, slot=1, state="interrupted")
    r = client.get(URL)
    assert r.status_code == 200, r.text
    assert r.json()["bundle"]["run"]["status"] == "interrupted"


def test_c10_an_interrupted_run_on_a_slot_not_in_the_index(client, made, monkeypatch):
    _live(made, monkeypatch, slot=3, state="interrupted")
    BR._update(made.base.dir, _bid(made), lambda i: i["forks"].pop())
    r = client.get(URL)
    assert r.status_code == 200, r.text
    assert r.json()["bundle"]["run"]["status"] == "interrupted"


def test_c10_an_interrupted_run_whose_fork_row_is_gone_logs_nothing(
    client, made, monkeypatch, caplog
):
    _live(made, monkeypatch, slot=2, state="interrupted")
    _delete_row("Tool Baseline-future-2")
    with caplog.at_level("ERROR", logger=BR.logger.name):
        r = client.get(URL)
    assert r.json()["bundle"]["run"]["status"] == "interrupted"
    assert not [x for x in caplog.records if x.name == BR.logger.name]


def test_c10_a_busy_read_of_a_live_or_finished_run(client, made, monkeypatch):
    from services import solve_queue as sq

    assert BR._LOCK.acquire(timeout=30)
    try:
        assert client.get(URL).json()["bundle"].get("run") is None  # no run
        _live(made, monkeypatch)
        assert client.get(URL).json()["bundle"]["run"]["status"] == "running"
        _set_run(made, status="aborted", reason="stopped")
        monkeypatch.setattr(sq.solve_queue, "get_job", lambda _id: None)
        run = client.get(URL).json()["bundle"]["run"]
        assert (run["status"], run["reason"]) == ("aborted", "stopped")
    finally:
        BR._LOCK.release()


def test_c10_a_job_on_another_slot_stopped_run_or_no_folder_does_not_run(
    client, made, monkeypatch
):
    ran = []
    monkeypatch.setattr(BR, "run_fork", lambda *a, **kw: ran.append(a) or [])
    # No index at the job's base_dir, and an index with no run.
    job = _job(made, 1, "r9")
    job.solver_config_json = json.dumps(
        {"run_id": "r9", "base_dir": str(made.dirs[0]), "slot": 1}
    )
    assert BR.run_queued(job, threading.Event()) == "aborted"
    assert BR.run_queued(_job(made, 1, "r9"), threading.Event()) == "aborted"
    _running(made, 1)
    assert BR.run_queued(_job(made, 2, "r9"), threading.Event()) == "aborted"
    nodir = _job(made, 1, "r9")
    nodir.storage_dir = ""
    assert BR.run_queued(nodir, threading.Event()) == "aborted"
    _set_run(made, status="aborted")
    assert BR.run_queued(_job(made, 1, "r9"), threading.Event()) == "aborted"
    assert ran == []
    assert BR.read(made.base.dir)["run"]["steps"]["1"] == {"status": "done"}


def test_c10_a_job_whose_fork_left_the_index_fails_by_its_project(
    client, made, monkeypatch
):
    ran = []
    monkeypatch.setattr(BR, "run_fork", lambda *a, **kw: ran.append(a) or [])
    _running(made, 3)
    BR._update(made.base.dir, _bid(made), lambda i: i["forks"].pop())
    job = _job(made, 3, "r9")
    job.project_id = "pid-3"
    assert BR.run_queued(job, threading.Event()) == "failed"
    step = BR.read(made.base.dir)["run"]["steps"]["3"]
    assert step["reason"] == "the fork 'pid-3' was deleted"
    assert ran == []


def test_c10_a_job_on_another_forks_folder_fails_by_the_forks_name(
    client, made, monkeypatch
):
    ran = []
    monkeypatch.setattr(BR, "run_fork", lambda *a, **kw: ran.append(a) or [])
    _running(made, 2)
    job = _job(made, 2, "r9")
    job.storage_dir = str(made.dirs[0])
    job.project_id = "pid-2"
    assert BR.run_queued(job, threading.Event()) == "failed"
    step = BR.read(made.base.dir)["run"]["steps"]["2"]
    assert (step["error_kind"], step["reason"]) == (
        "fork_deleted",
        "the fork 'Tool Baseline-future-2' was deleted",
    )
    assert ran == []


def test_c10_a_job_whose_folder_is_gone_never_runs(client, made, monkeypatch):
    import shutil

    ran = []
    monkeypatch.setattr(BR, "run_fork", lambda *a, **kw: ran.append(a) or [])
    _running(made, 2)
    # The folder goes after the ownership check read its metadata.
    monkeypatch.setattr(F, "is_bundle_owned", lambda *a, **kw: True)
    shutil.rmtree(made.dirs[1])
    assert BR.run_queued(_job(made, 2, "r9"), threading.Event()) == "failed"
    assert ran == []


def test_c10_chain_cancel_and_chain_failed_ignore_a_run_not_theirs(
    client, made, monkeypatch
):
    queued = []
    monkeypatch.setattr(
        BR,
        "_enqueue",
        lambda fork, **kw: (queued.append(fork) or SimpleNamespace(id=JOB_2), True),
    )
    nobase = _job(made, 1, "r9")
    nobase.solver_config_json = json.dumps(
        {"run_id": "r9", "base_dir": str(made.dirs[0]), "slot": 1}
    )
    BR.chain(nobase)
    BR.job_cancelled(nobase)
    BR.chain_failed(nobase)
    _running(made, 1)
    BR.chain(_job(made, 1, "old"))
    BR.job_cancelled(_job(made, 1, "old"))
    run = BR.read(made.base.dir)["run"]
    assert (run["status"], run["slot"]) == ("running", 1)
    _set_run(made, status="done", reason=None)
    BR.chain_failed(_job(made, 1, "r9"))
    assert BR.read(made.base.dir)["run"]["status"] == "done"
    assert queued == []


@pytest.mark.parametrize("meanwhile", ["stopped", "replaced", "no_run", "other"])
def test_c10_a_chain_never_moves_a_run_changed_while_it_reads_the_fork(
    client, made, monkeypatch, meanwhile
):
    from services import project_meta

    bid = _bid(made)
    queued = []
    monkeypatch.setattr(
        BR,
        "_enqueue",
        lambda fork, **kw: (queued.append(fork) or SimpleNamespace(id=JOB_2), True),
    )
    real = BR._fork_by_id

    def fork_by_id(db, fork, *a):
        if meanwhile == "stopped":
            _set_run(made, status="aborted")
        elif meanwhile == "replaced":
            _set_run(made, run_id="r10")
        elif meanwhile == "no_run":
            BR._update(made.base.dir, bid, lambda i: i.pop("run"))
        else:
            project_meta.update_key(
                made.base.dir, "scenario_bundle", lambda c: {**c, "bundle_id": "zzz"}
            )
        return real(db, fork, *a)

    monkeypatch.setattr(BR, "_fork_by_id", fork_by_id)
    _running(made, 1)
    BR.chain(_job(made, 1, "r9"))
    assert queued == []
    idx = json.loads((made.base.dir / "metadata.json").read_text())["scenario_bundle"]
    run = idx.get("run") or {}
    if meanwhile != "no_run":
        assert run["slot"] == 1


def test_c10_a_chain_whose_run_went_while_it_queued_writes_nothing(
    client, made, monkeypatch
):
    bid = _bid(made)

    def enqueue(fork, **kw):
        BR._update(made.base.dir, bid, lambda i: i.pop("run"))
        return SimpleNamespace(id=JOB_2), True

    monkeypatch.setattr(BR, "_enqueue", enqueue)
    _running(made, 1)
    BR.chain(_job(made, 1, "r9"))
    assert BR.read(made.base.dir).get("run") is None


def test_c10_the_chain_queues_only_later_forks(client, made, monkeypatch):
    queued = []
    monkeypatch.setattr(
        BR,
        "_enqueue",
        lambda fork, **kw: (
            queued.append(fork["slot"]) or SimpleNamespace(id=JOB_2),
            True,
        ),
    )
    _running(made, 2)
    BR.chain(_job(made, 2, "r9"))
    assert queued == [3]


def test_c10_the_finish_and_stop_writes_touch_only_their_running_run(client, made):
    bid = _bid(made)
    BR._stop(made.base.dir, bid, "r9", status="aborted", reason="x")  # no run
    BR._set_step(made.base.dir, bid, "r9", 1, status="done")  # no run
    assert BR.read(made.base.dir).get("run") is None
    _running(made, 3)
    BR._finish(made.base.dir, bid, "old")
    BR._stop(made.base.dir, bid, "old", status="aborted", reason="x")
    assert BR.read(made.base.dir)["run"]["status"] == "running"
    _set_run(made, status="aborted", reason="stopped")
    BR._finish(made.base.dir, bid, "r9")
    BR._stop(made.base.dir, bid, "r9", status="interrupted", reason="y")
    run = BR.read(made.base.dir)["run"]
    assert (run["status"], run["reason"]) == ("aborted", "stopped")


def test_c10_an_index_write_needs_this_bundles_readable_index(client, made):
    from services import project_meta

    bid = _bid(made)
    touched = []
    assert BR._update(made.base.dir, "other", touched.append) is None
    project_meta.update_key(
        made.base.dir, "scenario_bundle", lambda c: {**c, "schema_version": 7}
    )
    assert BR._update(made.base.dir, bid, touched.append) is None
    project_meta.update_key(made.base.dir, "scenario_bundle", lambda c: [bid])
    assert BR._update(made.base.dir, bid, touched.append) is None
    assert touched == []


def test_c10_forget_fork_with_no_or_an_unreadable_index(client, made, eh_base):
    from services import project_meta

    BR.forget_fork(made.dirs[0], "x")  # a folder with no index
    project_meta.update_key(
        made.base.dir, "scenario_bundle", lambda c: {**c, "schema_version": 7}
    )
    BR.forget_fork(made.base.dir, "x")


def test_c10_deleting_a_fork_of_a_finished_run_adds_no_step(client, made):
    _running(made, 1)
    _set_run(made, status="done", steps={"1": {"status": "done"}})
    r = client.delete("/api/projects/Tool Baseline-future-3")
    assert r.status_code == 200, r.text
    idx = BR.read(made.base.dir)
    assert idx["run"]["steps"] == {"1": {"status": "done"}}
    assert [f["slot"] for f in idx["forks"]] == [1, 2]


def test_c10_deleting_a_project_with_no_parent_is_fine(client, made):
    with chat_tools._acting() as (db, user):
        project_registry.create_root(db, user, "Unrelated")
    before = (made.base.dir / "metadata.json").read_text()
    r = client.delete("/api/projects/Unrelated")
    assert r.status_code == 200, r.text
    assert (made.base.dir / "metadata.json").read_text() == before


def test_c10_a_fork_delete_that_failed_keeps_it_in_the_index(client, made, monkeypatch):
    from routers import projects

    real = projects._retire_closed_dir

    def retire(target):
        if target.name == made.dirs[1].name:
            raise OSError("busy")
        return real(target)

    monkeypatch.setattr(projects, "_retire_closed_dir", retire)
    r = client.delete("/api/projects/Tool Baseline-future-2")
    assert r.status_code == 500
    assert "Failed to delete 'Tool Baseline-future-2'" in r.text
    assert [f["slot"] for f in BR.read(made.base.dir)["forks"]] == [1, 2, 3]
    # Its child deleted, the fork itself not: the fork stays in the index.
    _branch("Tool Baseline-future-2", "Branch of future 2")
    r = client.delete("/api/projects/Tool Baseline-future-2?cascade=true")
    assert r.status_code == 200, r.text
    assert r.json() == {
        "deleted": ["Branch of future 2"],
        "failed": ["Tool Baseline-future-2"],
    }
    assert [f["slot"] for f in BR.read(made.base.dir)["forks"]] == [1, 2, 3]


def test_c10_the_queue_parks_a_bundle_job_without_running_it(monkeypatch):
    from services import solve_queue as sq

    seen = []
    job = SimpleNamespace(id="00000000-0000-0000-0000-0000000000f2")
    monkeypatch.setattr(sq.solve_queue, "_claim", lambda *a: "parked")
    monkeypatch.setattr(BR, "run_queued", lambda j, ev: seen.append("run"))
    monkeypatch.setattr(
        sq.solve_queue, "_finish", lambda j, s, error=None: seen.append(s)
    )
    monkeypatch.setattr(BR, "chain", lambda j: seen.append("chain"))
    monkeypatch.setattr(BR, "job_cancelled", lambda j: seen.append("cancel"))
    sq.solve_queue._run_scenario_bundle_job(job)
    assert seen == []


@pytest.mark.parametrize("kind,evidence", [("scenario_bundle", False), ("solve", True)])
def test_c10_only_a_plain_job_records_run_evidence(monkeypatch, kind, evidence):
    from services import run_evidence, solve_job_store
    from services import solve_queue as sq

    seen = []
    monkeypatch.setattr(solve_job_store, "record_status", lambda j: None)
    monkeypatch.setattr(run_evidence, "start_queue_run", lambda j: seen.append("start"))
    monkeypatch.setattr(
        run_evidence, "publish_queue_run", lambda j, status: seen.append(status)
    )
    monkeypatch.setattr(sq.solve_queue._draining, "is_set", lambda: False)
    job = SimpleNamespace(
        id="00000000-0000-0000-0000-0000000000f3",
        kind=kind,
        cancelled=False,
        status="queued",
        error=None,
    )
    assert sq.solve_queue._claim(job, threading.Event(), None) == "claimed"
    sq.solve_queue._finish(job, "completed")
    assert seen == (["start", "completed"] if evidence else [])


def test_get_offers_the_write_bounds_and_the_stress_members(client, made):
    """PR B (GK B (83) Q3): the editor's hints are the validators' own."""
    body = client.get(URL).json()
    assert body["override_bounds"] is not None
    assert body["override_bounds"] == {
        "load_growth": [0.5, 3.0],
        "fuel_price": [0.1, 10.0],
        "availability_target": [0.9, 0.999999],
    }
    assert body["override_bounds"] == {k: list(v) for k, v in B.BOUNDS.items()}
    assert body["stress_members"] == ["best", "average", "worst"]
    assert body["stress_members"] == B.member_ids(made.base.dir)


def test_get_offers_the_bounds_with_no_bundle(client, eh_base):
    body = client.get(URL).json()
    assert body["bundle"] is None
    assert body["override_bounds"]["load_growth"] == [0.5, 3.0]


def test_c01_a_base_the_stress_bundle_cannot_host_is_refused_before_any_fork(
    client, eh_base
):
    """DC coherence C#01 (GK A C1-2): the default stress futures on a base
    whose time base is not a whole calendar year are a 409 naming the cause
    and the next action; no fork, no claim and no stage record is written."""
    r = client.post(URL)
    assert r.status_code == 409, r.text
    detail = r.json()["detail"]
    assert detail["error_kind"] == "scenario_stress_bundle_refused"
    assert detail["message"].endswith(B.BUNDLE_NEXT_ACTION)
    assert "internal error" not in detail["message"]
    meta = json.loads((eh_base.dir / "metadata.json").read_text())
    assert meta.get("scenario_bundle") is None and meta.get("study_chain") is None
    names = [p["name"] for p in client.get("/api/projects/").json()]
    assert not [n for n in names if "-future-" in n]
