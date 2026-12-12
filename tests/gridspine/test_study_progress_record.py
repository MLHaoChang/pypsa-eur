# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
The live progress record (pio/08): what a running stage reports between its
artifacts.

The unit commitment writes `dispatch.csv` only after its last window, so a
status read from artifacts alone said "dispatch 0/1" for the whole solve, which
is minutes on a two-week study. `Progress` now also writes each emitted tick to
`progress.json` in the run directory, and `stage_status` reads it for the
running stage only. Artifacts still decide every state: the record adds counts
and an elapsed time, never a state.
"""

import json
import threading
import time

import pytest

from gridspine.drivers import progress as progress_mod
from gridspine.drivers.progress import (
    PROGRESS_RECORD,
    PROGRESS_RUN,
    Progress,
    StudyAborted,
)
from gridspine.drivers.status import stage_status
from gridspine.drivers.study import StudyConfig, run_study

HOURS, WINDOW, OVERLAP, K = 48, 24, 8, 1
WINDOWS = 3  # t0 = 0, 16, 32 with step = window - overlap


def _read(path):
    return json.loads(path.read_text())


# --------------------------------------------------------------------------
# Progress writes the record
# --------------------------------------------------------------------------


def test_a_tick_is_written_to_the_record_with_its_stage_start(tmp_path):
    rec = tmp_path / PROGRESS_RECORD
    p = Progress(record=rec)
    p.tick("dispatch", 1, 3)
    first = _read(rec)
    p.tick("dispatch", 2, 3)
    second = _read(rec)
    assert (second["stage"], second["done"], second["total"]) == ("dispatch", 2, 3)
    # One stage, one start: later ticks keep it.
    assert second["stage_started_at"] == first["stage_started_at"]
    assert second["updated_at"] >= first["updated_at"]


def test_a_new_stage_restarts_the_clock(tmp_path, monkeypatch):
    from gridspine.drivers import progress as progress_mod

    clock = iter([100.0, 100.0, 160.0, 160.0])
    monkeypatch.setattr(progress_mod.time, "time", lambda: next(clock))
    rec = tmp_path / PROGRESS_RECORD
    p = Progress(record=rec)
    p.tick("ingest", 1, 1)
    assert _read(rec)["stage_started_at"] == 100.0
    p.tick("dispatch", 1, 3)
    assert (_read(rec)["stage"], _read(rec)["stage_started_at"]) == ("dispatch", 160.0)


def test_begin_writes_none_done_and_is_not_an_event(tmp_path):
    events = []
    rec = tmp_path / PROGRESS_RECORD
    p = Progress(lambda *e: events.append(e), record=rec)
    p.begin("dispatch", 3)
    body = _read(rec)
    assert (body["stage"], body["done"], body["total"]) == ("dispatch", 0, 3)
    assert body["stage_started_at"] is not None
    assert events == []  # the callback hears completed work only
    p.tick("dispatch", 1, 3)
    assert _read(rec)["stage_started_at"] == body["stage_started_at"]


def test_begin_honours_a_pending_stop(tmp_path):
    stop = threading.Event()
    stop.set()
    with pytest.raises(StudyAborted):
        Progress(stop_event=stop, record=tmp_path / PROGRESS_RECORD).begin(
            "dispatch", 3
        )


def test_a_new_run_removes_the_last_runs_record(tmp_path):
    rec = tmp_path / PROGRESS_RECORD
    rec.write_text(json.dumps({"stage": "dispatch", "done": 2, "total": 3}))
    Progress(record=rec)
    assert not rec.exists()


def test_a_record_that_cannot_be_written_never_fails_the_run(tmp_path):
    rec = tmp_path / PROGRESS_RECORD
    rec.mkdir()  # a directory where the file should be
    events = []
    p = Progress(lambda *e: events.append(e), record=rec)
    p.tick("dispatch", 1, 3)
    p.begin("ranking", 5)
    assert events == [("dispatch", 1, 3)]


def test_the_record_names_its_run(tmp_path):
    rec = tmp_path / PROGRESS_RECORD
    p = Progress(record=rec)
    p.tick("dispatch", 1, 3)
    run = (tmp_path / PROGRESS_RUN).read_text()
    assert len(run) == 32 and _read(rec)["run"] == run
    assert Progress(record=rec)._run_id != run  # a new run, a new nonce
    assert (tmp_path / PROGRESS_RUN).read_text() != run


def test_a_throttled_stage_still_ends_at_its_total(tmp_path):
    rec = tmp_path / PROGRESS_RECORD
    p = Progress(record=rec)
    for done in range(1, 8761):
        p.tick("ranking", done, 8760)
        if done == 8759:
            assert _read(rec)["done"] < 8759  # throttled meanwhile
    assert (_read(rec)["done"], _read(rec)["total"]) == (8760, 8760)


def test_a_failed_write_is_logged_once(tmp_path, monkeypatch, caplog):
    def refuse(*_a, **_k):
        raise OSError("disk full")

    monkeypatch.setattr(progress_mod.os, "replace", refuse)
    p = Progress(record=tmp_path / PROGRESS_RECORD)
    for done in range(1, 4):
        p.tick("dispatch", done, 3)
    assert [r for r in caplog.records if "not written" in r.getMessage()].__len__() == 1
    assert not list(tmp_path.glob("*.tmp"))


def test_the_callback_hears_the_same_events_with_or_without_a_record(tmp_path):
    def events(**kw):
        heard = []
        p = Progress(lambda *e: heard.append(e), **kw)
        for done in range(1, 1001):
            p.tick("ranking", done, 1000)
        return heard

    assert events() == events(record=tmp_path / PROGRESS_RECORD)


def test_without_a_record_nothing_is_written(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    Progress().tick("dispatch", 1, 3)
    assert list(tmp_path.iterdir()) == []


# --------------------------------------------------------------------------
# a real run keeps the record current
# --------------------------------------------------------------------------


def _config(outdir):
    return StudyConfig(outdir=outdir, hours=HOURS, k=K, window=WINDOW, overlap=OVERLAP)


def test_a_run_records_the_dispatch_total_before_the_first_window_is_solved(tmp_path):
    seen, windows = {}, []

    def callback(stage, done, total):
        if stage == "dispatch":
            windows.append(done)
        # The callback runs before the tick's own write, so at the first
        # window's event the record still holds what `begin` wrote.
        if (stage, done) == ("dispatch", 1):
            seen.update(_read(tmp_path / PROGRESS_RECORD))

    run_study(_config(tmp_path), progress=callback)
    assert (seen["stage"], seen["done"]) == ("dispatch", 0)
    # GK P1: the total announced before window 1 is the number of windows solved.
    assert seen["total"] == len(windows) == WINDOWS


def test_a_finished_run_leaves_no_record(tmp_path):
    run_study(_config(tmp_path))
    assert not (tmp_path / PROGRESS_RECORD).exists()
    assert not (tmp_path / PROGRESS_RUN).exists()
    assert not list(tmp_path.glob("*.tmp"))


def test_a_failed_run_leaves_no_record(tmp_path):
    stop = threading.Event()
    stop.set()
    with pytest.raises(StudyAborted):
        run_study(_config(tmp_path), stop_event=stop)
    assert not (tmp_path / PROGRESS_RECORD).exists()
    assert not (tmp_path / PROGRESS_RUN).exists()


def _outputs(outdir):
    # A file may name its own run directory; that is not a difference.
    return {
        p.relative_to(outdir).as_posix(): p.read_bytes().replace(
            str(outdir).encode(), b"<out>"
        )
        for p in sorted(outdir.rglob("*"))
        if p.is_file()
    }


def test_the_record_changes_no_output_and_a_failing_write_fails_nothing(
    tmp_path, monkeypatch
):
    """
    GK P2/P6: with the record, with it failing on every write, and without
    it, the run directory ends byte-identical (manifest timestamps aside).
    """
    with_record = tmp_path / "with"
    run_study(_config(with_record))

    real_replace = progress_mod.os.replace

    def refuse(src, dst, *a, **k):
        # Only the progress record's writes fail: `os` is one module, and the
        # run's other atomic writes (`inputs.json`, project-io 07) are not
        # what this test is about.
        if str(dst).endswith(PROGRESS_RECORD):
            raise OSError("disk full")
        return real_replace(src, dst, *a, **k)

    monkeypatch.setattr(progress_mod.os, "replace", refuse)
    failing = tmp_path / "failing"
    run_study(_config(failing))
    monkeypatch.undo()

    class NoRecord(Progress):
        def __init__(self, callback=None, stop_event=None, record=None):
            super().__init__(callback, stop_event)

    import gridspine.drivers.study as study_mod

    monkeypatch.setattr(study_mod, "Progress", NoRecord)
    without = tmp_path / "without"
    run_study(_config(without))

    a, b, c = _outputs(with_record), _outputs(failing), _outputs(without)
    assert sorted(a) == sorted(b) == sorted(c)
    for name in a:
        if name.rsplit("/", 1)[-1] in ("manifest.json", "ledger.json", "ledger.md"):
            continue  # differ between ANY two runs (their own time and paths), record or not
        assert a[name] == b[name] == c[name], name


# --------------------------------------------------------------------------
# stage_status reads it for the running stage only
# --------------------------------------------------------------------------

RUN = "a" * 32


def _write_record(outdir, record, run=RUN):
    import time

    # A live run's heartbeat keeps `updated_at` fresh; a test says otherwise
    # by passing one.
    record = {"updated_at": time.time(), **record}
    (outdir / PROGRESS_RUN).write_text(run)
    (outdir / PROGRESS_RECORD).write_text(json.dumps({"run": RUN, **record}))


def _dispatch_running(tmp_path, record, run=RUN):
    """A run directory past ingest, inside the unit commitment."""
    (tmp_path / "loads.csv").write_text("snapshot\n")
    _write_record(tmp_path, record, run)
    return stage_status(tmp_path)


def test_a_record_left_by_another_run_is_ignored_however_new(tmp_path):
    import time

    st = _dispatch_running(
        tmp_path,
        {
            "stage": "dispatch",
            "done": 2,
            "total": 3,
            "stage_started_at": time.time() + 3600,
            "updated_at": time.time() + 3600,
        },
        run="b" * 32,
    )
    assert st["stages"]["dispatch"] == {"state": "running", "done": 0, "total": 1}


def test_a_record_without_its_run_file_is_ignored(tmp_path):
    (tmp_path / "loads.csv").write_text("snapshot\n")
    (tmp_path / PROGRESS_RECORD).write_text(
        json.dumps({"run": RUN, "stage": "dispatch", "done": 1, "total": 3})
    )
    assert stage_status(tmp_path)["stages"]["dispatch"]["total"] == 1


def test_an_empty_run_nonce_matches_nothing(tmp_path):
    # An empty progress.run names no run, even when the record's nonce is empty too.
    (tmp_path / "loads.csv").write_text("snapshot\n")
    (tmp_path / PROGRESS_RUN).write_text("\n")
    (tmp_path / PROGRESS_RECORD).write_text(
        json.dumps({"run": "", "stage": "dispatch", "done": 1, "total": 3})
    )
    assert stage_status(tmp_path)["stages"]["dispatch"]["total"] == 1


@pytest.mark.parametrize("done, shown", [(7, 3), (-2, 0)])
def test_the_count_is_clamped_to_the_total(tmp_path, done, shown):
    st = _dispatch_running(tmp_path, {"stage": "dispatch", "done": done, "total": 3})
    d = st["stages"]["dispatch"]
    # Clamped, and still running: a record never completes a stage.
    assert (d["state"], d["done"], d["total"]) == ("running", shown, 3)


def test_the_running_dispatch_reports_its_windows_and_elapsed_time(tmp_path):
    import time

    st = _dispatch_running(
        tmp_path,
        {
            "stage": "dispatch",
            "done": 1,
            "total": 3,
            "stage_started_at": time.time() - 90,
            "updated_at": time.time(),
        },
    )
    d = st["stages"]["dispatch"]
    assert (d["state"], d["done"], d["total"]) == ("running", 1, 3)
    assert 89 <= d["elapsed_s"] < 120
    # The record adds counts, never a state, and only to the running stage.
    assert "elapsed_s" not in st["stages"]["ingest"]
    assert st["stages"]["ranking"] == {"state": "pending", "done": 0, "total": 1}
    assert st["status"] == "running"


def test_a_record_for_another_stage_is_ignored(tmp_path):
    st = _dispatch_running(
        tmp_path, {"stage": "ingest", "done": 1, "total": 1, "stage_started_at": 0.0}
    )
    assert st["stages"]["dispatch"] == {"state": "running", "done": 0, "total": 1}


@pytest.mark.parametrize(
    "body",
    [
        "not json",
        json.dumps(["dispatch", 1, 3]),
        json.dumps({"run": RUN, "stage": "dispatch", "done": 1, "total": "three"}),
        json.dumps({"run": RUN, "stage": "dispatch", "done": 1, "total": 3})[:-5],
        json.dumps({"stage": "dispatch", "done": "one", "total": 3}),
        json.dumps({"stage": "dispatch"}),
    ],
)
def test_an_unreadable_record_is_ignored(tmp_path, body):
    (tmp_path / "loads.csv").write_text("snapshot\n")
    (tmp_path / PROGRESS_RUN).write_text(RUN)
    (tmp_path / PROGRESS_RECORD).write_text(body)
    assert stage_status(tmp_path)["stages"]["dispatch"] == {
        "state": "running",
        "done": 0,
        "total": 1,
    }


def test_a_record_without_a_start_gives_counts_but_no_clock(tmp_path):
    st = _dispatch_running(tmp_path, {"stage": "dispatch", "done": 2, "total": 3})
    d = st["stages"]["dispatch"]
    assert (d["done"], d["total"]) == (2, 3) and "elapsed_s" not in d


def test_a_stage_done_on_disk_ignores_the_record(tmp_path):
    (tmp_path / "dispatch.csv").write_text("snapshot\n")
    st = _dispatch_running(
        tmp_path, {"stage": "dispatch", "done": 1, "total": 3, "stage_started_at": 0.0}
    )
    assert st["stages"]["dispatch"] == {"state": "done", "done": 1, "total": 1}


def test_a_per_hour_stage_keeps_its_disk_count_and_gains_the_clock(tmp_path):
    import time

    for name in ("loads.csv", "dispatch.csv", "metrics.csv"):
        (tmp_path / name).write_text("x\n")
    (tmp_path / "selected.csv").write_text("hour\n7\n19\n")
    (tmp_path / "lf_7_bus.csv").write_text("x\n")
    _write_record(
        tmp_path,
        {
            "stage": "loadflow",
            "done": 2,
            "total": 9,
            "stage_started_at": time.time() - 5,
        },
    )
    lf = stage_status(tmp_path)["stages"]["loadflow"]
    assert (lf["state"], lf["done"], lf["total"]) == ("running", 1, 2)
    assert lf["elapsed_s"] >= 4


# --------------------------------------------------------------------------
# After a hard kill (project-io 13): a record no heartbeat keeps fresh is dead
# --------------------------------------------------------------------------


def test_a_record_left_by_a_killed_run_shows_no_growing_clock(tmp_path):
    import time

    # SIGKILL two hours into the dispatch: close() never ran, the nonces still
    # match, and the last heartbeat is older than the bound.
    record = {
        "stage": "dispatch",
        "done": 1,
        "total": 3,
        "stage_started_at": time.time() - 7200,
        "updated_at": time.time() - 360,
    }
    first = _dispatch_running(tmp_path, record)["stages"]["dispatch"]
    time.sleep(1.1)
    second = stage_status(tmp_path)["stages"]["dispatch"]
    assert first == second == {"state": "running", "done": 0, "total": 1}


def test_a_record_without_a_heartbeat_is_not_overlaid(tmp_path):
    (tmp_path / "loads.csv").write_text("snapshot\n")
    (tmp_path / PROGRESS_RUN).write_text(RUN)
    body = {"run": RUN, "stage": "dispatch", "done": 1, "total": 3}
    (tmp_path / PROGRESS_RECORD).write_text(
        json.dumps({**body, "stage_started_at": 0.0})
    )
    assert stage_status(tmp_path)["stages"]["dispatch"] == {
        "state": "running",
        "done": 0,
        "total": 1,
    }


@pytest.mark.parametrize(
    "updated_at", ["soon", None, [1], True, float("nan"), float("inf"), -float("inf")]
)
def test_a_record_with_an_unreadable_heartbeat_is_not_overlaid(tmp_path, updated_at):
    # A bool is not a time, NaN and inf are not a heartbeat (GK A R4).
    st = _dispatch_running(
        tmp_path, {"stage": "dispatch", "done": 1, "total": 3, "updated_at": updated_at}
    )
    assert st["stages"]["dispatch"]["total"] == 1


@pytest.mark.parametrize(
    "offset, live",
    [(-299, True), (-300, True), (-301, False), (299, True), (301, False)],
)
def test_the_bound_is_five_minutes_either_way(tmp_path, monkeypatch, offset, live):
    # Pinned with literals, never via the constant (GK A R4). A beat further
    # ahead than the bound is a clock step, not a live run.
    import time

    now = 1_000_000.0
    monkeypatch.setattr(time, "time", lambda: now)
    st = _dispatch_running(
        tmp_path,
        {
            "stage": "dispatch",
            "done": 1,
            "total": 3,
            "stage_started_at": now - 600,
            "updated_at": now + offset,
        },
    )
    d = st["stages"]["dispatch"]
    if live:
        assert (d["done"], d["total"], d["elapsed_s"]) == (1, 3, 600.0)
    else:
        assert d == {"state": "running", "done": 0, "total": 1}


def test_a_stale_record_adds_no_live_field_anywhere(tmp_path):
    import time

    record = {
        "stage": "dispatch",
        "done": 1,
        "total": 3,
        "stage_started_at": time.time() - 7200,
    }
    stale = _dispatch_running(tmp_path, {**record, "updated_at": time.time() - 301})
    (tmp_path / PROGRESS_RECORD).unlink()
    (tmp_path / PROGRESS_RUN).unlink()
    without = stage_status(tmp_path)
    # A dead run's record changes nothing: the answer is the one without it.
    assert stale == without


def test_the_bound_outlasts_several_missed_heartbeats():
    from gridspine.drivers.status import STALE_AFTER_S

    # A busy machine may delay a beat or two; it must not hide a live run.
    assert STALE_AFTER_S >= 5 * progress_mod.HEARTBEAT_S


def _beats(monkeypatch):
    """Count heartbeat writes: an Event per beat, so no test waits on timing."""
    seen = []
    cond = threading.Condition()
    real = Progress._beat

    def beat(self):
        out = real(self)
        with cond:
            seen.append(out)
            cond.notify_all()
        return out

    monkeypatch.setattr(Progress, "_beat", beat)
    monkeypatch.setattr(progress_mod, "HEARTBEAT_S", 0.01)

    def wait(n):
        with cond:
            assert cond.wait_for(lambda: len(seen) >= n, timeout=10)
        return seen

    return wait


def test_the_heartbeat_moves_updated_at_between_ticks(tmp_path, monkeypatch):
    wait = _beats(monkeypatch)
    rec = tmp_path / PROGRESS_RECORD
    p = Progress(record=rec)
    try:
        p.begin("dispatch", 3)
        first = _read(rec)
        wait(2)
        later = _read(rec)
        # No tick: only the heartbeat moved it, and it moved nothing else.
        assert later["updated_at"] >= first["updated_at"]
        assert {k: v for k, v in later.items() if k != "updated_at"} == {
            k: v for k, v in first.items() if k != "updated_at"
        }
    finally:
        p.close()


def test_a_beat_writes_the_counts_as_they_are_now(tmp_path):
    rec = tmp_path / PROGRESS_RECORD
    p = Progress(record=rec)
    try:
        p.tick("dispatch", 1, 3)
        p.tick("dispatch", 2, 3)
        assert p._beat() is True
        assert (_read(rec)["done"], _read(rec)["total"]) == (2, 3)
    finally:
        p.close()


class _WatchedLock:
    # The Progress lock, telling a test when another thread waits on it.
    # Removing the lock anywhere in Progress turns the waits below into a
    # thread that simply finishes, and the race it allowed shows on disk.

    def __init__(self):
        self._lock = threading.Lock()
        self._cond = threading.Condition()
        self._waiting = set()

    def __enter__(self):
        me = threading.get_ident()
        with self._cond:
            self._waiting.add(me)
            self._cond.notify_all()
        self._lock.acquire()
        with self._cond:
            self._waiting.discard(me)
        return self

    def __exit__(self, *exc):
        self._lock.release()

    def blocked_or_done(self, thread):
        """Wait until `thread` waits on this lock or has finished."""

        def settled():
            return thread.ident in self._waiting or not thread.is_alive()

        deadline = time.monotonic() + 10
        while True:
            with self._cond:
                if self._cond.wait_for(settled, timeout=0.05):
                    return
            assert time.monotonic() < deadline, "thread neither waited nor finished"
            thread.join(timeout=0.05)


def _race(p, rec, monkeypatch, during):
    # Run `during` in another thread while this thread's next record write
    # has built its body and not yet written it; return that thread.
    lock = p._lock = _WatchedLock()
    real_write = p._write
    other = []

    def write(path, text):
        if path == rec and not other:
            t = threading.Thread(target=during)
            other.append(t)
            t.start()
            lock.blocked_or_done(t)
        real_write(path, text)

    monkeypatch.setattr(p, "_write", write)
    return other


def test_a_tick_during_a_beat_is_not_rolled_back(tmp_path, monkeypatch):
    # GK A R1: the beat has read the counts; a tick comes in before its write.
    # With the lock the tick waits and writes last; without it the beat's
    # older counts land on top.
    rec = tmp_path / PROGRESS_RECORD
    p = Progress(record=rec)
    p.tick("dispatch", 1, 3)
    other = _race(p, rec, monkeypatch, lambda: p.tick("dispatch", 2, 3))
    try:
        assert p._beat() is True
        other[0].join(timeout=5)
        assert not other[0].is_alive()
        assert _read(rec)["done"] == 2
    finally:
        p.close()


def test_a_beat_started_while_a_tick_writes_leaves_the_ticks_counts(
    tmp_path, monkeypatch
):
    rec = tmp_path / PROGRESS_RECORD
    p = Progress(record=rec)
    p.tick("dispatch", 1, 3)
    other = _race(p, rec, monkeypatch, p._beat)
    try:
        p.tick("dispatch", 2, 3)
        other[0].join(timeout=5)
        assert not other[0].is_alive()
        assert _read(rec)["done"] == 2
    finally:
        p.close()


def test_close_during_a_tick_leaves_no_record(tmp_path, monkeypatch):
    # GK A R2: close() comes in while a tick is about to write. With the lock
    # it waits and removes the record after; without it the tick writes the
    # record back after close removed it.
    rec = tmp_path / PROGRESS_RECORD
    p = Progress(record=rec)
    p.tick("dispatch", 1, 3)
    other = _race(p, rec, monkeypatch, p.close)
    p.tick("dispatch", 2, 3)
    other[0].join(timeout=5)
    assert not other[0].is_alive()
    assert not rec.exists() and not rec.with_name(PROGRESS_RUN).exists()


def test_close_during_a_beat_leaves_no_record(tmp_path, monkeypatch):
    rec = tmp_path / PROGRESS_RECORD
    p = Progress(record=rec)
    p.tick("dispatch", 1, 3)
    other = _race(p, rec, monkeypatch, p.close)
    p._beat()
    other[0].join(timeout=5)
    assert not other[0].is_alive()
    assert not rec.exists() and not rec.with_name(PROGRESS_RUN).exists()


def test_a_write_failure_after_a_success_is_logged_again(tmp_path, monkeypatch, caplog):
    real = progress_mod.os.replace
    fail = [True]

    def replace(src, dst):
        if fail[0]:
            raise OSError("disk full")
        real(src, dst)

    monkeypatch.setattr(progress_mod.os, "replace", replace)
    p = Progress(record=tmp_path / PROGRESS_RECORD)
    try:
        p.tick("dispatch", 1, 3)
        p.tick("dispatch", 2, 3)  # still failing: no second line
        fail[0] = False
        p.tick("dispatch", 3, 3)  # written: the failure is over
        fail[0] = True
        p._beat()  # fails anew: logged again
        lines = [r for r in caplog.records if "not written" in r.getMessage()]
        assert len(lines) == 2
    finally:
        fail[0] = False
        p.close()


def test_the_loop_survives_whatever_a_beat_raises(monkeypatch, caplog):
    monkeypatch.setattr(progress_mod, "HEARTBEAT_S", 0.0)
    calls = []

    class Flaky:
        def _beat(self):
            calls.append(1)
            if len(calls) == 1:
                raise ValueError("not an OSError")
            return False  # closed: the one way out besides collection

    flaky = Flaky()
    progress_mod._heartbeat_loop(lambda: flaky, threading.Event())
    assert len(calls) == 2
    assert any("heartbeat failed" in r.getMessage() for r in caplog.records)


def test_an_integer_too_large_for_a_float_is_not_a_heartbeat(tmp_path):
    (tmp_path / "loads.csv").write_text("snapshot\n")
    (tmp_path / PROGRESS_RUN).write_text(RUN)
    body = {"run": RUN, "stage": "dispatch", "done": 1, "total": 3}
    text = json.dumps(body)[:-1] + ', "updated_at": 1' + "0" * 400 + "}"
    (tmp_path / PROGRESS_RECORD).write_text(text)
    assert stage_status(tmp_path)["stages"]["dispatch"]["total"] == 1


def test_a_failed_write_does_not_stop_the_heartbeat(tmp_path, monkeypatch):
    # GK A R3: a disk briefly full must not make a live run read dead.
    rec = tmp_path / PROGRESS_RECORD
    p = Progress(record=rec)
    try:
        p.begin("dispatch", 3)
        before = _read(rec)["updated_at"]
        real = progress_mod.os.replace
        calls = []

        def replace(src, dst):
            calls.append(dst)
            if len(calls) == 1:
                raise OSError("disk full")
            real(src, dst)

        monkeypatch.setattr(progress_mod.os, "replace", replace)
        assert p._beat() is True  # failed, logged, keeps beating
        assert p._beat() is True  # and the next beat writes
        assert len(calls) == 2 and _read(rec)["updated_at"] >= before
    finally:
        p.close()


def test_after_close_no_beat_writes_and_the_thread_is_dead(tmp_path, monkeypatch):
    wait = _beats(monkeypatch)
    rec = tmp_path / PROGRESS_RECORD
    p = Progress(record=rec)
    p.begin("dispatch", 3)
    thread = p._heartbeat
    wait(1)
    p.close()
    # close() joined it, and a beat called after close writes nothing.
    assert not thread.is_alive()
    assert p._beat() is False
    p.tick("dispatch", 2, 3)
    assert not rec.exists() and not rec.with_name(PROGRESS_RUN).exists()


def test_the_heartbeat_starts_with_the_first_record(tmp_path):
    # Before the first begin/tick there is no record to keep fresh, and the
    # heartbeat must not invent one.
    p = Progress(record=tmp_path / PROGRESS_RECORD)
    try:
        assert p._heartbeat is None
        p.begin("dispatch", 3)
        assert p._heartbeat.is_alive()
    finally:
        p.close()


def test_a_progress_without_a_record_has_no_heartbeat():
    p = Progress()
    p.tick("dispatch", 1, 3)
    assert p._heartbeat is None


def test_a_dropped_progress_stops_its_heartbeat_and_leaves_the_record(
    tmp_path, monkeypatch
):
    import gc

    # GK A R6: collected without close(), the thread exits within one beat;
    # the record stays for the bound to age out.
    monkeypatch.setattr(progress_mod, "HEARTBEAT_S", 0.01)
    rec = tmp_path / PROGRESS_RECORD
    p = Progress(record=rec)
    p.begin("dispatch", 3)
    thread = p._heartbeat
    del p
    gc.collect()
    thread.join(timeout=5)
    assert not thread.is_alive()
    assert rec.exists() and rec.with_name(PROGRESS_RUN).exists()


def test_a_bool_heartbeat_is_not_a_time_even_near_now(tmp_path, monkeypatch):
    import time

    # GK A R4: True would read as 1.0, which is "now" on this clock.
    monkeypatch.setattr(time, "time", lambda: 1.0)
    st = _dispatch_running(
        tmp_path, {"stage": "dispatch", "done": 1, "total": 3, "updated_at": True}
    )
    assert st["stages"]["dispatch"]["total"] == 1


class _FakeBeat:
    def __init__(self):
        self.joined = []

    def join(self, timeout=None):
        self.joined.append(timeout)


def test_close_joins_the_heartbeat_bounded(tmp_path):
    p = Progress(record=tmp_path / PROGRESS_RECORD)
    p._heartbeat = beat = _FakeBeat()
    p.close()
    assert len(beat.joined) == 1 and beat.joined[0] is not None


def test_close_before_any_record_has_no_heartbeat_to_join(tmp_path):
    p = Progress(record=tmp_path / PROGRESS_RECORD)
    p.close()  # no heartbeat yet: nothing to join, nothing raised
    assert not (tmp_path / PROGRESS_RUN).exists()


def test_close_from_the_heartbeat_thread_does_not_join_itself(tmp_path):
    p = Progress(record=tmp_path / PROGRESS_RECORD)
    p._heartbeat = threading.current_thread()
    p.close()  # a self-join would raise RuntimeError
    assert not (tmp_path / PROGRESS_RUN).exists()


def test_the_loop_ends_quietly_once_its_progress_is_gone(monkeypatch):
    monkeypatch.setattr(progress_mod, "HEARTBEAT_S", 0.0)
    # Called directly: a collected Progress ends the loop, it never raises.
    assert progress_mod._heartbeat_loop(lambda: None, threading.Event()) is None


# --------------------------------------------------------------------------
# project-io 14: the progress pair alone counts as started only while live
# --------------------------------------------------------------------------


def _pair_only(tmp_path, record=None, run=RUN, body=None):
    (tmp_path / PROGRESS_RUN).write_text(run)
    if body is None:
        body = json.dumps(
            {
                "run": RUN,
                "stage": "ingest",
                "done": 0,
                "total": 1,
                "updated_at": time.time(),
                **(record or {}),
            }
        )
    (tmp_path / PROGRESS_RECORD).write_text(body)
    return stage_status(tmp_path)


def test_a_fresh_progress_pair_alone_reads_as_started(tmp_path):
    st = _pair_only(tmp_path)
    assert st["status"] == "running"
    assert st["stages"]["ingest"]["state"] == "running"


@pytest.mark.parametrize("how", ["stale", "other_run", "unreadable"])
def test_a_dead_or_foreign_progress_pair_alone_reads_as_not_started(tmp_path, how):
    kw = {
        "stale": {"record": {"updated_at": time.time() - 3600}},
        "other_run": {"run": "b" * 32},
        "unreadable": {"body": "{not json"},
    }[how]
    st = _pair_only(tmp_path, **kw)
    assert st["status"] == "not started"
    assert {v["state"] for v in st["stages"].values()} == {"pending"}


def test_a_stale_progress_pair_beside_an_artifact_reads_as_started(tmp_path):
    (tmp_path / "loads.csv").write_text("snapshot\n")
    st = _pair_only(tmp_path, record={"updated_at": time.time() - 3600})
    assert st["status"] == "running"


def test_a_temp_file_left_by_a_kill_mid_write_is_part_of_the_pair(tmp_path):
    (tmp_path / (PROGRESS_RECORD + ".k3j9x.tmp")).write_text("{")
    (tmp_path / (PROGRESS_RUN + ".q81zz.tmp")).write_text(RUN)
    st = _pair_only(tmp_path, record={"updated_at": time.time() - 3600})
    assert st["status"] == "not started"


def test_the_heartbeat_traceback_is_logged_once_per_failure_streak(monkeypatch, caplog):
    import gc  # noqa: F401

    monkeypatch.setattr(progress_mod, "HEARTBEAT_S", 0.01)
    p = Progress()
    calls = {"n": 0}
    outcomes = [
        RuntimeError("a"),
        RuntimeError("b"),
        RuntimeError("c"),
        True,
        RuntimeError("d"),
    ]

    def beat():
        calls["n"] += 1
        o = outcomes[min(calls["n"], len(outcomes)) - 1]
        if calls["n"] > len(outcomes):
            return False
        if isinstance(o, Exception):
            raise o
        return True

    monkeypatch.setattr(p, "_beat", beat)
    with caplog.at_level("WARNING"):
        t = threading.Thread(
            target=progress_mod._heartbeat_loop, args=(lambda: p, threading.Event())
        )
        t.start()
        t.join(timeout=5)
    assert not t.is_alive()
    tracebacks = [r for r in caplog.records if r.exc_info]
    assert len(tracebacks) == 2  # first of the streak, and the one after a success
    assert len([r for r in caplog.records if "still failing" in r.getMessage()]) == 2
