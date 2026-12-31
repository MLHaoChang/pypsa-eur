"""A stopped run ends its solve at once, whatever the solve does, and leaves nothing behind."""

import json
import multiprocessing
import os
import signal
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

import highspy
import numpy as np
import pypsa
import pytest
import scipy.sparse as sp
from linopy import solvers

from services import highs_worker
from services.solve_queue import solve_queue
from services.solver import own_process, quadratic_costs, run_deadline
from tests.conftest import build_network

BACKEND = Path(__file__).resolve().parents[1]
STATUS = highspy.HighsModelStatus
_WAIT_S = 60.0


def _until(true, seconds: float = _WAIT_S):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if got := true():
            return got
        time.sleep(0.02)
    raise AssertionError(f"not within {seconds:g} s")


def _model(cols=12, seed=0, quadratic=True, method=None, whole=False) -> highspy.Highs:
    """A random model that has a plan."""
    r = np.random.default_rng(seed)
    rows = cols // 2
    h = highspy.Highs()
    h.setOptionValue("output_flag", False)
    h.addVars(cols, np.zeros(cols), np.full(cols, 10.0))
    h.changeColsCost(cols, np.arange(cols, dtype=np.int32), r.normal(size=cols))
    a = sp.random(rows, cols, density=min(1.0, 20 / cols), random_state=seed).tocsr()
    b = a @ r.uniform(0, 10, cols)
    starts, at = a.indptr.astype(np.int32), a.indices.astype(np.int32)
    h.addRows(rows, b - 0.5, b + 0.5, a.nnz, starts, at, a.data)
    if quadratic:
        at = np.arange(cols + 1, dtype=np.int32)
        h.passHessian(cols, cols, 1, at, at[:-1], r.uniform(0.01, 1.0, cols))
        h.setOptionValue(quadratic_costs.OPTION, quadratic_costs.VALUE)
    if whole:
        kinds = np.ones(cols, dtype=np.int32)
        h.changeColsIntegrality(cols, np.arange(cols, dtype=np.int32), kinds)
    if method:
        h.setOptionValue("solver", method)
    return h


def _long(kind: str) -> highspy.Highs:
    """A model that takes far longer than a test."""
    if kind == "quadratic":
        return _model(6000)
    if kind == "linear":
        return _model(20000, quadratic=False)
    return _model(12000, quadratic=False, method=kind)


def _solves() -> list:
    return [p for p in multiprocessing.active_children() if p.name == "solve"]


def _gone(pid: int) -> bool:
    try:
        return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0] == "Z"
    except OSError:
        return True


class _Run(threading.Thread):
    """linopy's runner on a thread, stopped as the app stops it."""

    def __init__(self, h):
        super().__init__(daemon=True)
        self.h, self.raised = h, None

    def run(self):
        try:
            solvers._run_highs_with_keyboard_interrupt(self.h)
        except BaseException as exc:  # noqa: BLE001 - the stop is a KeyboardInterrupt
            self.raised = exc

    def stop(self):
        from services.solver.runtime import _async_raise_in_thread

        assert _async_raise_in_thread(self.ident, KeyboardInterrupt) == 1


def _started(h) -> _Run:
    run = _Run(h)
    run.start()
    if own_process.needed(h):
        _until(_solves)
    time.sleep(2.0)
    assert run.is_alive(), "the model is solved too fast for this test"
    return run


# ── Which solves, and what they answer ─────────────────────────────────────


@pytest.mark.parametrize(
    "options, needed",
    [
        ({}, True),
        ({"quadratic": False}, False),
        ({"quadratic": False, "whole": True}, False),
        ({"quadratic": False, "method": "simplex"}, False),
        ({"quadratic": False, "method": "ipm"}, True),
        ({"quadratic": False, "method": "pdlp"}, True),
    ],
)
def test_which_solves_have_a_process_of_their_own(options, needed):
    assert own_process.needed(_model(**options)) is needed


@pytest.mark.parametrize("method", [None, "ipm"])
@pytest.mark.parametrize("seed", range(2, 10))
def test_the_answer_is_the_one_of_the_app(seed, method):
    quadratic = method is None
    here = _model(seed=seed, quadratic=quadratic, method=method)
    there = _model(seed=seed, quadratic=quadratic, method=method)
    here.run()
    solvers._run_highs_with_keyboard_interrupt(there)
    assert there.getModelStatus() == here.getModelStatus() == STATUS.kOptimal
    assert there.getObjectiveValue() == here.getObjectiveValue()
    for name in highs_worker.ANSWER:
        a, b = getattr(there.getSolution(), name), getattr(here.getSolution(), name)
        assert list(a) == list(b), name
    assert there.getInfo().primal_solution_status == 2
    assert there.getInfo().mip_gap == here.getInfo().mip_gap
    assert there.getRunTime() >= 0
    assert not _solves()


def test_every_part_of_a_model_reaches_the_process():
    """Sense, offset, options and a row without an end."""
    h = _model()
    h.changeObjectiveSense(highspy.ObjSense.kMaximize)
    n = h.getNumCol()
    at = np.arange(n + 1, dtype=np.int32)
    h.passHessian(n, n, 1, at, at[:-1], np.full(n, -0.01))
    h.changeObjectiveOffset(1000.0)
    h.addRow(-highspy.kHighsInf, 90.0, n, at[:-1], np.ones(n))
    head = own_process._head(h, 5.0)
    assert head["options"] == {
        "output_flag": False,
        "qp_regularization_value": 1e-12,
        "time_limit": 5.0,
    }
    solvers._run_highs_with_keyboard_interrupt(h)
    there = h.getModelStatus(), h.getObjectiveValue()
    h.__dict__.clear()
    h.clearSolver()
    highspy._core._Highs.run(h)
    assert there == (h.getModelStatus(), h.getObjectiveValue())
    assert there[0] == STATUS.kOptimal and there[1] > 1000.0


def test_a_model_without_a_plan():
    h = _model()
    n = h.getNumCol()
    h.addRow(1000.0, 1000.0, n, np.arange(n, dtype=np.int32), np.ones(n))
    solvers._run_highs_with_keyboard_interrupt(h)
    assert h.getModelStatus() == STATUS.kInfeasible
    assert h.getInfo().primal_solution_status != 2


# ── Stopping ───────────────────────────────────────────────────────────────


@pytest.mark.parametrize("kind", ["quadratic", "pdlp", "linear"])
def test_a_stop_ends_the_solve(kind):
    run = _started(_long(kind))
    pids = [p.pid for p in _solves()]
    run.stop()
    run.join(15)
    assert not run.is_alive()
    assert isinstance(run.raised, KeyboardInterrupt)
    assert not _solves()
    assert all(map(_gone, pids))


def test_stopping_twice_is_stopping_once():
    child = own_process._Child(_long("quadratic"))
    thread = threading.Thread(target=child.run, daemon=True)
    thread.start()
    _until(_solves)
    child.cancelSolve()
    child.cancelSolve()
    thread.join(15)
    assert not thread.is_alive() and not _solves()
    child.cancelSolve()
    assert child.h.getModelStatus() == STATUS.kInterrupt


def test_a_stop_before_the_process_is_there(monkeypatch):
    sent = []
    monkeypatch.setattr(highs_worker, "send", lambda *a: sent.append(a))
    child = own_process._Child(_model())
    child.cancelSolve()
    child.run()
    assert not sent and not _solves()
    assert child.h.getModelStatus() == STATUS.kInterrupt


def test_a_stop_just_as_the_solve_ends(monkeypatch):
    """The answer is in the pipe, not yet read: the run is stopped, and the process has gone."""
    plain, waiting = own_process._Child._answer, threading.Event()

    def answer(self, conn):
        assert conn.poll(_WAIT_S)
        waiting.set()
        assert self._stopped.wait(_WAIT_S)
        return plain(self, conn)

    monkeypatch.setattr(own_process._Child, "_answer", answer)
    run = _Run(_model())
    run.start()
    assert waiting.wait(_WAIT_S)
    run.stop()
    run.join(15)
    assert isinstance(run.raised, KeyboardInterrupt)
    assert run.h.getModelStatus() == STATUS.kInterrupt
    assert not _solves()


# ── A process that ends by itself, or answers wrongly ──────────────────────


def test_a_process_ended_from_outside_is_a_failure():
    run = _started(_long("quadratic"))
    _solves()[0].kill()
    run.join(15)
    assert isinstance(run.raised, own_process.NoAnswer)
    assert str(run.raised) == own_process.NO_ANSWER
    assert not _solves()


def _child_with(answer, monkeypatch):
    """A solve whose process gives ``answer(head, vectors)`` in place of its own."""
    plain = highs_worker.receive
    monkeypatch.setattr(
        highs_worker, "receive", lambda conn, kinds: answer(*plain(conn, kinds))
    )
    return own_process._Child(_model())


@pytest.mark.parametrize(
    "change",
    [
        lambda head, v: v.update(col_value=v["col_value"][:-1]),
        lambda head, v: v.update(row_dual=np.zeros(1)),
        lambda head, v: v.pop("col_dual"),
        lambda head, v: head.pop("status"),
        lambda head, v: head.update(status=99),
        lambda head, v: head.update(status="7"),
        lambda head, v: head.update(status=True),
        lambda head, v: head.update(objective=None),
        lambda head, v: head.update(objective=[1.0]),
        lambda head, v: head.update(info=[]),
        lambda head, v: head["info"].update(other=1.0),
        lambda head, v: head["info"].update(primal_solution_status=2.5),
        lambda head, v: head["info"].update(primal_solution_status=10**30),
    ],
)
def test_an_answer_that_does_not_fit_is_none(change, monkeypatch):
    def answer(head, vectors):
        change(head, vectors)
        return head, vectors

    child = _child_with(answer, monkeypatch)
    with pytest.raises(own_process.NoAnswer):
        child.run()
    assert not {"getSolution", "getModelStatus"} & set(vars(child.h))


def test_a_half_answer_is_none():
    ours, theirs = multiprocessing.Pipe()
    theirs.send_bytes(b"{}")
    theirs.send_bytes(b"col_value")
    theirs.send_bytes(np.zeros(3).tobytes())
    theirs.close()
    with pytest.raises(EOFError):
        highs_worker.receive(ours, {"col_value": np.float64})


@pytest.mark.parametrize(
    "parts",
    [
        [b"[]"],
        [b"{"],
        [b"{}", b"other"],
        [b"{}", b"a", b"12345678", b"a"],
        [b"{}", b"a", b"123"],
    ],
)
def test_a_message_of_another_kind_is_refused(parts):
    ours, theirs = multiprocessing.Pipe()
    for part in parts:
        theirs.send_bytes(part)
    with pytest.raises(ValueError):
        highs_worker.receive(ours, {"a": np.float64})


# ── The time limit ─────────────────────────────────────────────────────────


def test_a_run_may_last_a_day():
    with run_deadline.one_run():
        assert own_process._Child(_model()).limit == pytest.approx(24 * 3600, abs=5)


def test_the_shorter_limit_holds():
    h = _model()
    h.setOptionValue("time_limit", 50.0)
    with run_deadline.one_run():
        assert own_process._Child(h).limit == 50.0
    with run_deadline.one_run(20.0):
        assert own_process._Child(h).limit == pytest.approx(20.0, abs=1)


@pytest.mark.parametrize("limit", [1e6, 3e6, 1e300])
def test_any_limit_of_the_user_is_taken(limit):
    h = _model()
    h.setOptionValue("time_limit", limit)
    solvers._run_highs_with_keyboard_interrupt(h)
    assert h.getModelStatus() == STATUS.kOptimal


def test_the_solver_keeps_to_the_limit():
    h = _long("quadratic")
    h.setOptionValue("time_limit", 2.0)
    solvers._run_highs_with_keyboard_interrupt(h)
    assert h.getModelStatus() == STATUS.kTimeLimit
    assert not _solves()


def test_a_solve_far_past_its_limit_is_ended_without_a_plan(monkeypatch):
    child = own_process._Child(_long("quadratic"))
    child.limit = 1e5
    monkeypatch.setattr(own_process, "GRACE_S", 2.0 - child.limit)
    child.run()
    assert child.h.getModelStatus() == STATUS.kTimeLimit
    assert np.isnan(child.h.getObjectiveValue())
    assert child.h.getInfo().primal_solution_status == 0
    assert not _solves()


# ── The process itself ─────────────────────────────────────────────────────

_APP = """
import sys, threading
sys.path.insert(0, {backend!r})
from tests.test_stop_ends_solve import _long, _solves, _until, own_process
if __name__ == "__main__":
    child = own_process._Child(_long({kind!r}))
    threading.Thread(target=child.run, daemon=True).start()
    print(_until(_solves)[0].pid, flush=True)
    threading.Event().wait()
"""


@pytest.mark.skipif(sys.platform != "linux", reason="reads /proc")
@pytest.mark.parametrize("kind", ["quadratic", "pdlp"])
def test_the_solve_ends_with_its_app(kind, tmp_path):
    script = tmp_path / "app.py"
    script.write_text(_APP.format(backend=str(BACKEND), kind=kind))
    app = subprocess.Popen([sys.executable, script], stdout=subprocess.PIPE, text=True)
    try:
        pid = int(app.stdout.readline())
        clock = os.sysconf("SC_CLK_TCK")

        def seconds():
            stat = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
            return (int(stat[11]) + int(stat[12])) / clock

        _until(lambda: seconds() > 4.0)  # past its start: it solves
        assert not _gone(pid)
    finally:
        app.send_signal(signal.SIGKILL)
        app.wait()
    _until(lambda: _gone(pid), 10)


def _environment(conn):
    """In place of the solve: what is left of the environment when the model is asked for."""
    plain = highs_worker.receive

    def receive(c, kinds):
        conn.send_bytes(json.dumps(sorted(os.environ)).encode())
        return plain(c, kinds)

    highs_worker.receive = receive
    highs_worker.solve_on(conn)


def test_the_process_has_no_settings_of_the_app(monkeypatch):
    monkeypatch.setenv("SOME_API_KEY", "x")
    spawn = multiprocessing.get_context("spawn")
    ours, theirs = spawn.Pipe()
    p = spawn.Process(target=_environment, args=(theirs,), daemon=True)
    p.start()
    theirs.close()
    assert ours.poll(_WAIT_S)
    assert json.loads(ours.recv_bytes()) == []
    ours.close()
    p.join(15)
    assert not p.is_alive()


# ── Whole runs ─────────────────────────────────────────────────────────────


def _slow_quadratic() -> pypsa.Network:
    r = np.random.default_rng(1)
    n = pypsa.Network(snapshots=range(4000))
    n.add("Bus", "b")
    n.add("Load", "l", bus="b", p_set=r.uniform(100, 200, 4000))
    for i in range(30):
        n.add(
            "Generator",
            f"g{i}",
            bus="b",
            p_nom=r.uniform(8, 20),
            marginal_cost=r.uniform(1, 100),
            ramp_limit_up=0.05,
            ramp_limit_down=0.05,
        )
    n.generators["marginal_cost_quadratic"] = r.uniform(0.001, 0.1, 30)
    n.add("Generator", "last", bus="b", p_nom=300.0, marginal_cost=500.0)
    return n


def test_a_stopped_run_saves_nothing_and_the_next_one_starts(
    client, install_network, tmp_projects_dir, project_storage_dir, session_ctx
):
    from tests.test_solve_queue import _save_project, _wait_for_terminal

    install_network(_slow_quadratic(), name="slow")
    _save_project(client, "slow")
    files = list(project_storage_dir("slow").glob("*.nc"))
    install_network(build_network(), name="next")
    _save_project(client, "next")
    install_network(build_network(), name="open")
    before = [p.read_bytes() for p in files]
    assert files

    slow, after = (
        client.post("/api/simulation/queue", json={"project_id": name}).json()
        for name in ("slow", "next")
    )
    _until(_solves)
    time.sleep(2.0)
    assert solve_queue.get_job(uuid.UUID(str(slow["id"])))["status"] == "running"
    begin = time.monotonic()
    for _ in range(2):
        r = client.post(f"/api/simulation/queue/{slow['id']}/abort")
        assert r.status_code == 200, r.text
    assert _wait_for_terminal(slow["id"], timeout=30)["status"] == "aborted"
    assert time.monotonic() - begin < 15
    assert _wait_for_terminal(after["id"], timeout=60)["status"] == "completed"
    assert not _solves()
    assert [p.read_bytes() for p in files] == before


def test_a_run_whose_solve_ends_by_itself_fails_with_a_sentence(
    client, install_network, tmp_projects_dir, session_ctx
):
    from tests.test_solve_queue import _save_project, _wait_for_terminal

    install_network(_slow_quadratic(), name="slow")
    _save_project(client, "slow")
    install_network(build_network(), name="open")
    job = client.post("/api/simulation/queue", json={"project_id": "slow"}).json()
    _until(_solves)[0].kill()
    done = _wait_for_terminal(job["id"], timeout=60)
    assert done["status"] == "failed", done
    assert own_process.NO_ANSWER in json.dumps(done), done
