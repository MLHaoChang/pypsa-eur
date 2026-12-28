# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""The user's own optimisation marks the study stage "Inputs and assumptions" as done, in both ways of running it."""

from __future__ import annotations

import json
import shutil
import threading
import time
import uuid

import pandas as pd
import pytest

from services import flow_service, project_meta, solver_service, study_chain
from services.reports import chapters
from services.solve_queue import solve_queue
from services.solver_service import SolverConfig
from services.study_chain import bundle as B
from services.study_chain import marking, run_record
from services.study_chain import record as R
from tests.conftest import build_network
from tests.test_study_chain_every_site import SITES, _call, site  # noqa: F401 - a fixture

ROW = {"item": "PUE", "value": 1.2, "unit": "", "source": "assumed"}
WAYS = ["queue", "direct"]


def _wait(read, what, timeout=90.0):
    end = time.time() + timeout
    while time.time() < end:
        got = read()
        if got:
            return got
        time.sleep(0.05)
    raise AssertionError(f"{what} did not happen in time")


class Case:
    """One saved project that a run can start on."""

    def __init__(self, client, name, folder, ctx):
        self.client, self.name, self.folder, self.ctx = client, name, folder, ctx

    def rows(self, *rows):
        (self.folder / "eh_template.json").write_text(
            json.dumps({"id": "eh_datacenter", "ledger": list(rows)})
        )

    def start(self, way):
        if way == "direct":
            r = self.client.post("/api/simulation/run")
            assert r.status_code == 200, r.text
            return None
        r = self.client.post("/api/simulation/queue", json={"project_id": self.name})
        assert r.status_code == 200, r.text
        return uuid.UUID(str(r.json()["id"]))

    def end(self, job):
        """The run's outcome."""
        if job is not None:
            ends = ("completed", "failed", "aborted")
            return _wait(
                lambda: (
                    (solve_queue.get_job(job) or {}).get("status") in ends
                    and solve_queue.get_job(job)["status"]
                ),
                "the end of the job",
            )
        state = self.ctx().solver_state
        return _wait(
            lambda: state["status"] != "running" and state["status"],
            "the end of the run",
        )

    def run(self, way, expect="completed"):
        assert self.end(self.start(way)) == expect

    def log(self):
        return "\n".join(self.ctx().solver_state["log_queue"].history())

    def stage(self, stage="inputs"):
        got = self.client.get(f"/api/projects/{self.name}/study-chain")
        assert got.status_code == 200, got.text
        return next(s for s in got.json()["stages"] if s["stage"] == stage)


@pytest.fixture
def case(client, install_network, tmp_projects_dir, project_storage_dir, session_ctx):
    install_network(build_network(solve=False), name="Q1")
    saved = client.post("/api/projects/Q1", params={"force": True, "rebind": True})
    assert saved.status_code == 200, saved.text
    made = Case(client, "Q1", project_storage_dir("Q1"), lambda: session_ctx(client))
    made.rows(ROW)
    return made


@pytest.fixture
def held(monkeypatch):
    """A solver that finishes when it is told to, after the run has read its inputs."""

    class Held:
        begun, go = threading.Event(), threading.Event()
        outcome = ("ok", "optimal")

    held = Held()
    held.begun, held.go = threading.Event(), threading.Event()

    def solver(config, network, lock, stop, log, state_update=None, **_):
        with lock:
            state_update.on_inputs()
        held.begun.set()
        assert held.go.wait(60)
        log.put(None)
        return held.outcome

    from routers import simulation

    monkeypatch.setattr(solver_service, "run_simulation", solver)
    monkeypatch.setattr(simulation, "run_simulation", solver)
    yield held
    held.go.set()


@pytest.mark.parametrize("way", WAYS)
def test_a_finished_run_marks_the_stage_and_an_edited_row_undoes_it(case, way):
    before = case.stage()
    assert (before["status"], before["covers"]) == ("not_run", None)
    assert before["marking"]["where"] == "here"
    case.run(way)
    row = case.stage()
    assert (row["status"], row["freshness"], row["marking"]) == ("done", "fresh", None)
    assert row["covers"] == (
        "Covers the assumption rows the last optimisation used, not later changes to the network."
    )
    assert row["state"] is None
    assert run_record.NOT_WRITTEN not in case.log()
    case.rows({**ROW, "value": 1.3})
    row = case.stage()
    assert (row["status"], row["covers"]) == ("out_of_date", None)
    assert row["stale_because"] == ["ledger:item:PUE"]
    case.run(way)
    assert case.stage()["status"] == "done"


def test_the_other_stages_stay_open_and_say_that_the_app_cannot_finish_them(case):
    case.run("direct")
    for stage in R.STAGES[1:]:
        row = case.stage(stage)
        assert row["status"] == "not_run" and row["marking"]["reason"]
        assert row["state"] == "Not tracked yet"


@pytest.mark.parametrize(
    "changed, code",
    [([ROW, {**ROW, "item": "New"}], "ledger_new:New"), ([], "ledger:item:PUE")],
)
def test_a_row_added_or_removed_after_the_run_is_seen(case, changed, code):
    case.run("direct")
    case.rows(*changed)
    assert case.stage()["stale_because"] == [code]


@pytest.mark.parametrize("way", WAYS)
def test_the_rows_are_the_ones_at_the_start_of_the_run(case, held, way, request):
    request.addfinalizer(solve_queue.resume)
    if way == "queue":
        solve_queue.pause()
    job = case.start(way) if way == "queue" else None
    case.rows({**ROW, "value": 1.4})  # while the job waits
    if way == "queue":
        solve_queue.resume()
    else:
        job = case.start(way)
    assert held.begun.wait(60)
    held.go.set()
    assert case.end(job) == "completed"
    assert case.stage()["status"] == "done"
    held.begun.clear()
    held.go.clear()
    job = case.start(way)
    assert held.begun.wait(60)
    case.rows({**ROW, "value": 1.5})  # while it runs
    held.go.set()
    assert case.end(job) == "completed"
    assert case.stage()["stale_because"] == ["ledger:item:PUE"]


def test_the_rows_are_read_under_the_lock_of_the_run(case, monkeypatch):
    seen = []
    lock = case.ctx().mutation_lock

    def free():
        got = lock.acquire(blocking=False)
        if got:
            lock.release()
        seen.append(got)

    def read(self):
        t = threading.Thread(target=free)
        t.start()
        t.join()

    monkeypatch.setattr(run_record.RunRecord, "read_inputs", read)
    case.run("direct")
    assert seen == [False]


@pytest.mark.parametrize("way", WAYS)
def test_a_second_run_on_the_same_rows_keeps_the_record(case, way, monkeypatch):
    times = iter(f"2026-01-0{d}T00:00:00+00:00" for d in range(1, 9))
    real = R._now
    monkeypatch.setattr(R, "_now", lambda now: real(now) if now else next(times))
    case.run(way)
    first = case.stage()["record"]
    study_chain.record_stage(
        case.folder, "load", network_fingerprint=R.fingerprint("n")
    )
    case.run(way)
    assert case.stage()["record"] == first
    pinned = case.stage("load")["record"]["inputs"]["upstream"]["inputs"]
    assert pinned == R.record_fingerprint(case.stage()["record"])
    case.rows({**ROW, "value": 1.3})
    case.run(way)
    assert case.stage()["record"]["ran_at"] != first["ran_at"]
    assert "upstream:inputs:changed" in case.stage("load")["stale_because"]


def _periods(n):
    n.set_snapshots(pd.MultiIndex.from_product([[2030, 2040], n.snapshots]))
    n.investment_periods = [2030, 2040]


@pytest.mark.parametrize(
    "fields",
    [
        {"solve_strategy": "full"},
        {"solve_strategy": "rolling"},
        {"solve_strategy": "rolling", "fixed_sizes": "nameplate"},
        {"solve_strategy": "myopic", "multi_investment_periods": True, "investment_periods": [2030, 2040], "voll": 0.0},
    ],
    ids=["full", "rolling", "operational", "myopic"],
)  # fmt: skip
def test_every_kind_of_optimisation_marks(case, fields):
    ctx = case.ctx()
    if fields.get("solve_strategy") == "myopic":
        _periods(ctx.network)
    ctx.solver_state["solver_config"] = SolverConfig(**fields)
    case.run("direct")
    assert case.stage()["status"] == "done"


@pytest.mark.parametrize("way", WAYS)
def test_a_load_flow_alone_marks_nothing(case, held, way):
    held.go.set()
    case.ctx().solver_state["solver_config"] = SolverConfig(mode="pf")
    case.run(way)
    assert case.stage()["status"] == "not_run"
    assert run_record.NOT_WRITTEN not in case.log()


@pytest.mark.parametrize("way", WAYS)
@pytest.mark.parametrize(
    "outcome, ends",
    [(("aborted", "user"), "aborted"), (("warning", "infeasible"), "failed")],
)
def test_a_run_without_a_result_marks_nothing_and_keeps_the_last(
    case, held, way, outcome, ends
):
    held.go.set()
    case.run(way)
    first = case.stage()
    case.rows({**ROW, "value": 1.3})
    held.outcome = outcome
    case.run(way, ends)
    row = case.stage()
    assert (row["status"], row["record"]) == ("out_of_date", first["record"])


def test_a_run_that_was_replaced_marks_nothing(case, held):
    case.start("direct")
    assert held.begun.wait(60)
    worker = case.ctx().solver_state["thread"]
    assert case.client.post("/api/simulation/force_reset").status_code < 300
    held.go.set()
    worker.join(60)
    assert case.stage()["status"] == "not_run"


@pytest.mark.parametrize("way", WAYS)
def test_a_refused_write_leaves_the_run_fine_and_its_log_says_so(
    case, way, monkeypatch
):
    def refuse(*a, **kw):
        raise OSError("no space left on device")

    case.run(way)
    first = case.stage()["record"]
    case.rows({**ROW, "value": 1.3})
    monkeypatch.setattr(study_chain.project_meta, "update_key", refuse)
    case.run(way)
    assert case.log().count(run_record.NOT_WRITTEN) == 1
    monkeypatch.undo()
    assert case.stage()["record"] == first


@pytest.mark.parametrize("damage", ["marker", "store", "metadata"])
def test_a_damaged_project_is_never_called_done(case, held, damage):
    held.go.set()
    if damage == "marker":
        (case.folder / "eh_template.json").write_text("{")
    elif damage == "store":
        project_meta.update_key(case.folder, study_chain.META_KEY, lambda _: "broken")
    else:
        (case.folder / "metadata.json").write_text("{")
    case.run("direct")
    assert run_record.NOT_WRITTEN in case.log()
    assert case.stage()["status"] == ("not_run" if damage == "marker" else "unreadable")


def test_a_deleted_project_is_not_brought_back(case, held):
    case.start("direct")
    assert held.begun.wait(60)
    state = case.ctx().solver_state
    shutil.move(case.folder, case.folder.parent / "gone")
    held.go.set()
    _wait(lambda: state["status"] == "completed", "the end of the run")
    assert not case.folder.exists()


def test_a_folder_without_its_project_gets_no_record(case, held):
    case.start("direct")
    assert held.begun.wait(60)
    state = case.ctx().solver_state
    (case.folder / "metadata.json").unlink()
    held.go.set()
    _wait(lambda: state["status"] == "completed", "the end of the run")
    assert not (case.folder / "metadata.json").exists()


def test_a_renamed_project_gets_its_record(case, held):
    job = case.start("direct")
    assert held.begun.wait(60)
    case.client.post("/api/projects/Q1/rename", json={"new_name": "Q2"})
    held.go.set()
    assert case.end(job) == "completed"
    stored = project_meta.read_key(case.folder, study_chain.META_KEY)
    assert stored["records"]["inputs"]["status"] == "done"


def test_a_scenario_copy_keeps_the_records_of_its_own_run(case):
    project_meta.update_key(
        case.folder, B.OVERRIDES_KEY, lambda _: {B.LOAD_GROWTH: 1.2}
    )
    case.run("queue")
    assert run_record.NOT_WRITTEN not in case.log()
    assert project_meta.read_key(case.folder, study_chain.META_KEY) is None
    assert marking.of(case.folder, "inputs")["by"] == ["scenario_copy"]


def test_a_project_that_was_never_saved_records_nothing():
    record = run_record.RunRecord(None, SolverConfig(), None)
    record.read_inputs()
    record.write()  # no folder, no log line, no error


def test_the_solves_inside_a_study_mark_nothing(case):
    """A study calls the solver itself, without a record."""
    import queue

    ctx = case.ctx()
    got = solver_service.run_simulation(
        SolverConfig(),
        ctx.network,
        ctx.mutation_lock,
        threading.Event(),
        queue.SimpleQueue(),
    )
    assert got[0] == "ok"
    assert case.stage()["status"] == "not_run"


def test_only_the_users_own_runs_make_a_record():
    import pathlib

    root = pathlib.Path(run_record.__file__).parents[2]
    users = {
        str(p.relative_to(root))
        for folder in ("services", "routers", "harness")
        for p in (root / folder).rglob("*.py")
        if "RunRecord(" in p.read_text(encoding="utf-8")
    }
    assert users == {"routers/simulation.py", "services/solve_queue.py"}


def test_a_project_without_rows_says_that_there_was_nothing_to_check(case):
    (case.folder / "eh_template.json").unlink()
    case.run("direct")
    row = case.stage()
    assert row["status"] == "done"
    assert row["state"] == "Done, nothing to check"
    assert row["covers"] == (
        "This project has no assumption rows, so there was nothing to check."
    )
    case.rows(ROW)  # rows that came later were not read
    assert case.stage()["stale_because"] == ["ledger_new:PUE"]


@pytest.mark.parametrize("site", SITES, indirect=True)  # noqa: F811
def test_every_site_marks_it_and_keeps_it(site, held, session_ctx):  # noqa: F811
    held.go.set()
    client = site["client"]
    one = Case(client, site["name"], site["folder"], lambda: session_ctx(client))
    one.run("direct")
    row = one.stage()
    assert (row["status"], row["freshness"]) == ("done", "fresh"), row
    error, _cards, told = _call(site, "study_chain_gate", {"stage": "inputs"})
    assert error is None
    assert '"passed": true' in told and row["covers"] in told
    chain = study_chain.chain_state(site["folder"])
    noted = chapters.study_stages_payload(chain)["stages"][0]
    assert (noted["status"], noted["note"]) == ("done", row["covers"])
    assert (
        client.post(f"/api/projects/{one.name}", params={"force": True}).status_code
        == 200
    )
    copied = client.post(
        f"/api/projects/{one.name}_b", params={"force": True, "rebind": True}
    )
    assert copied.status_code == 200, copied.text
    assert one.stage()["record"] == row["record"]
    two = Case(client, f"{one.name}_b", None, one.ctx).stage()
    assert two["record"] == row["record"]
    if two["status"] != "done":  # the copy's own reasons are named, never the rows
        assert two["stale_because"] == []


@pytest.mark.parametrize(
    "names, words",
    [
        (["A"], "The assumption “A” was added after it ran."),
        (["A", "B"], "These assumptions were added after it ran: “A” and “B”."),
        (list("ABC"), "These assumptions were added after it ran: “A”, “B” and “C”."),
        (list("ABCDE"), "These assumptions were added after it ran: “A”, “B”, “C” and 2 more."),
    ],
)  # fmt: skip
def test_the_report_names_the_rows_that_were_added(case, names, words):
    """The page's words (``outOfDateLines``)."""
    case.run("direct")
    case.rows(ROW, *({**ROW, "item": n} for n in names))
    chain = study_chain.chain_state(case.folder)
    note = chapters.study_stages_payload(chain)["stages"][0]["note"]
    assert words[1:] in note


def test_an_older_record_does_not_judge_rows_added_later(case):
    study_chain.record_stage(case.folder, "inputs", ledger_keys=["item:PUE"])
    stored = project_meta.read_key(case.folder, study_chain.META_KEY)
    assert R.ALL_ROWS not in stored["records"]["inputs"]["inputs"]
    case.rows(ROW, {**ROW, "item": "New"})
    assert case.stage()["status"] == "done"


@pytest.mark.parametrize("way", WAYS)
def test_a_scenario_marks_its_own_project_and_not_the_one_it_came_from(
    case, way, project_storage_dir
):
    case.run("direct")
    assert (
        case.client.post("/api/projects/Q1", params={"force": True}).status_code == 200
    )
    made = case.client.post(
        "/api/projects/S1",
        params={"force": True, "rebind": True, "parent_project_override": "Q1"},
    )
    assert made.status_code == 200, made.text
    before = (case.folder / "metadata.json").read_bytes()
    child = Case(case.client, "S1", project_storage_dir("S1"), case.ctx)
    assert child.folder != case.folder
    child.rows({**ROW, "value": 1.7})
    child.run(way)
    assert child.stage()["status"] == "done"
    assert (case.folder / "metadata.json").read_bytes() == before


def test_a_project_that_is_solved_and_nothing_else_reads_as_no_fault(case):
    case.run("direct")
    items = {
        i["code"]: i
        for s in case.client.get("/api/projects/Q1/flow").json()["sections"]
        for i in s["items"]
        if i["code"].startswith("study_chain_")
    }
    assert set(items) == {f"study_chain_{s}" for s in R.STAGES}
    assert {i["severity"] for i in items.values()} == {"info"}
    load = items.pop("study_chain_load")["message"]
    assert load.endswith(
        ": not tracked yet. The app can't tell whether this project has a data-centre load, so this step stays open. "
        "If it has none, there is nothing to do here."
    )
    for stage in R.STAGES[2:]:
        assert items[f"study_chain_{stage}"]["message"].endswith(": not tracked yet.")


def test_the_report_says_that_the_app_does_not_track_a_stage_and_not_to_run_it(case):
    """The study may have run on its own page: neither "Not run yet" nor "Run" is known."""
    case.run("direct")
    chain = study_chain.chain_state(case.folder)
    chain["stages"] = marking.shown(case.folder, chain["stages"], False)
    stages = chapters.study_stages_payload(chain)
    table = chapters.study_method_table(stages, "/x")
    assert [r[1] for r in table.rows] == ["Done"] + ["Not tracked yet"] * 7
    assert (
        sum(
            "on their own pages" in d for d in chapters.study_method_disclosures(stages)
        )
        == 1
    )
    limits = chapters.study_limitations_payload(stages)
    advice = json.dumps(chapters.study_recommendations_payload(stages, limits, []))
    assert "Not run yet" not in advice and "Run " not in advice
    assert "Not tracked yet" in advice
    assert ".." not in advice and ".)" not in advice


def test_the_report_and_the_page_give_the_same_words(case, monkeypatch):
    """Also for reliability, where the copies can't draw this network's diagram."""
    from routers import reports

    read = {}
    real = reports._current_chapter_sources
    monkeypatch.setattr(
        reports,
        "_current_chapter_sources",
        lambda project: read.update(real(project)) or read,
    )
    case.run("queue")
    made = case.client.post(f"/api/projects/{case.name}/reports", json={})
    assert made.status_code < 300, made.text
    for row in read["study_chain"]["stages"]:
        page = case.stage(row["stage"])
        for key in ("status", "state", "covers", "marking"):
            assert row[key] == page[key], (row["stage"], key)
    line = case.stage("ram")["marking"]["line"]
    assert "Critical bus" in line
    notes = {
        s["stage"]: s["note"]
        for s in chapters.study_stages_payload(read["study_chain"])["stages"]
    }
    assert notes["ram"] == line


def test_an_undo_after_the_run_keeps_the_record(case):
    assert (
        case.client.post(
            "/api/network/buses", json={"name": "later", "carrier": "AC"}
        ).status_code
        < 300
    )
    case.run("queue")
    held = case.stage()
    assert held["status"] == "done"
    assert case.client.post("/api/network/undo").status_code == 200
    assert case.stage()["record"] == held["record"]
    assert case.stage()["status"] == "done"


@pytest.mark.parametrize(
    "rows", [[{**ROW, "value": 9}], [], [ROW, {**ROW, "item": "B"}]]
)
def test_an_out_of_date_step_asks_for_the_optimisation_again(case, rows):
    """A changed, a removed and an added row alike, in the report and among the open items."""
    case.run("queue")
    case.rows(*rows)
    chain = study_chain.chain_state(case.folder)
    chain["stages"] = marking.shown(case.folder, chain["stages"])
    stages = chapters.study_stages_payload(chain)
    assert stages["stages"][0]["note"].endswith("ran. Run the optimisation again.") or (
        stages["stages"][0]["note"].endswith("changed. Run the optimisation again.")
    )
    limits = chapters.study_limitations_payload(stages)
    advice = chapters.study_recommendations_payload(stages, limits, [])
    assert "Run the optimisation again." in json.dumps(advice)
    assert "Re-run Inputs" not in json.dumps(advice)
    items = {i["code"]: i for i in flow_service.study_chain_items(case.folder)}
    assert items["study_chain_inputs"]["message"].endswith(
        "Run the optimisation again."
    )


def test_rows_that_cannot_be_read_now_are_not_judged_and_a_nameless_one_has_its_key():
    a, b = {"item": "A", "value": 1}, {"key": "b", "value": 2}
    record = R.build_record(
        "inputs", status=R.DONE, ledger=[a], records={}, all_rows=True
    )
    row = lambda rows: R.evaluate({"inputs": record}, rows)[0]  # noqa: E731
    assert row([a])["freshness"] == R.FRESH
    assert row(None)["freshness"] == R.UNKNOWN
    (key,) = set(R.ledger_index([b]))
    assert row([a, b])["stale_because"] == [f"ledger_new:{key}"]


def test_a_read_compares_the_network_only_for_a_stage_that_reads_it(case, monkeypatch):
    """The flow is polled, and the compare takes seconds on a large project."""
    asked = []
    real = study_chain.network_probe
    monkeypatch.setattr(
        study_chain, "network_probe", lambda *a: asked.append(a) or real(*a)
    )

    def read(what):
        asked.clear()
        got = case.client.get(f"/api/projects/{case.name}/{what}")
        assert got.status_code == 200, got.text
        return got.json(), len(asked)

    assert read("flow")[1] == 0
    case.run("queue")
    _flow, compared = read("flow")
    chain, compared_too = read("study-chain")
    assert (compared, compared_too) == (0, 0)
    assert chain["network"]["note"] is None and not chain["network"]["compared"]
    fingerprint = study_chain.current_network_fingerprint(
        case.name, case.ctx().registry_key
    )
    study_chain.record_stage(case.folder, "planning", network_fingerprint=fingerprint)
    assert read("flow")[1] == 1 and read("study-chain")[1] == 1
