"""Progress and abort for a long driver run — the two things a job runner needs.

The backend's solve queue gives a job a `stop_event` and a log queue and runs
it on one thread (`services/solve_queue.py`). `Progress` is the whole of what
`drivers/` needs to live in that queue: a callback the runner turns into log
lines, and a stop it polls where the time actually goes — inside the unit
commitment's window loop, the AC year pass and the per-hour screening, not
only at stage boundaries. A year is ~2 h of UC plus ~20 min of screening; a
stop checked once per stage is not a stop.

`tick` EMITS BEFORE IT CHECKS. The event that was just completed is real work
and the runner should see it; the stop then takes effect before the next unit
of work begins. Reversing the two would throw away a window that had already
been solved.

Emission is throttled to ~100 events per stage (always the first and the
last) so a 8760-hour pass does not write 8760 log lines; the stop is checked
on EVERY tick, throttled or not. No imports beyond the standard library: this
module is on the boundary the backend calls.

With a `record` path, every emitted tick is also written there (`progress.json`
in the run directory): the stage, its done/total and when the stage began.
`drivers.status` reads it for the running stage, whose own artifacts say
nothing until the stage ends — the unit commitment writes `dispatch.csv` only
once every window is solved. The record is a live view, never an artifact:
- it is bound to its run by a nonce, kept beside it in `progress.run`, which
  the status reader compares, so a record left by an older run is never read
  as this one's (a timestamp alone would trust two clocks);
- `close()` removes both when the run ends, done or failed, so a finished run
  directory holds exactly what it held before the record existed;
- a write that fails is logged once and never fails or slows the run;
- a heartbeat thread rewrites its `updated_at` every `HEARTBEAT_S` while the
  run lives, ticks or not. A hard kill (SIGKILL, OOM, a reclaimed container)
  skips `close()` but also kills the heartbeat, so the reader knows a record
  whose `updated_at` has stopped moving belongs to a dead run
  (`drivers.status.STALE_AFTER_S`, project-io 13). Ticks alone cannot say
  that: one unit commitment window can outlast any bound.
"""

import json
import logging
import os
import tempfile
import threading
import time
import uuid
import weakref
from pathlib import Path

#: The file name of the live record in a run directory.
PROGRESS_RECORD = "progress.json"
#: The file beside it that names the run the record belongs to.
PROGRESS_RUN = "progress.run"

#: Seconds between heartbeats of a live record.
HEARTBEAT_S = 30.0

_log = logging.getLogger(__name__)


class StudyAborted(RuntimeError):
    """The run stopped because its `stop_event` was set.

    A control-flow signal, not a failure of the model: the driver still writes
    its `StageError` artifact so the UI renders where it stopped, and a run
    aborted after the dispatch stage resumes with `from_dispatch`.
    """


class Progress:
    """Wraps a caller's `progress(stage, done, total)` and its stop event.

    Both are optional; the no-callback, no-stop instance is what a CLI run
    uses and costs one attribute lookup per tick.
    """

    #: at most this many events per stage, first and last always emitted
    MAX_EVENTS_PER_STAGE = 100

    def __init__(self, callback=None, stop_event=None, record=None):
        self._callback = callback
        self._stop_event = stop_event
        self._stage = None
        self._record = Path(record) if record is not None else None
        self._stage_started_at = None
        self._run_id = uuid.uuid4().hex
        self._write_failed = False
        # What the record shows now, (stage, done, total, stage_started_at),
        # set by the run and stamped by every write. One lock serialises the
        # run's writes, the heartbeat's and close(), so a beat never writes
        # older counts over a tick nor a record after close (GK A R1, R2).
        self._shown = None
        self._lock = threading.Lock()
        self._closed = threading.Event()
        self._heartbeat = None
        if self._record is not None:
            # A record left by an earlier run describes that run, not this one:
            # remove it, then name this run, so a leftover the removal missed
            # still carries the wrong nonce.
            self._remove(self._record)
            self._write(self._record.with_name(PROGRESS_RUN), self._run_id)

    def tick(self, stage: str, done: int, total: int) -> None:
        """Report one completed unit of `stage`, then honour a pending stop."""
        if stage != self._stage:
            self._stage_started_at = time.time()
        self._stage = stage
        if self._emits(done, total):
            if self._callback is not None:
                self._callback(stage, int(done), int(total))
            self._write_record(stage, int(done), int(total))
        self.check(stage)

    def begin(self, stage: str, total: int) -> None:
        """Say `stage` has started, with `total` units ahead and none done yet.

        Only the live record hears it: the callback's events are completed
        work, and nothing is completed yet. It still honours a pending stop.
        """
        if stage != self._stage:
            self._stage_started_at = time.time()
        self._stage = stage
        self._write_record(stage, 0, int(total))
        self.check(stage)

    def check(self, stage: str = None) -> None:
        """Raise `StudyAborted` if the stop is set. Cheap enough to call in a loop."""
        if self._stop_event is not None and self._stop_event.is_set():
            raise StudyAborted(f"aborted during {stage or self._stage or 'the run'}")

    def close(self) -> None:
        """Remove the record and its run name: the run has ended."""
        if self._record is None:
            return
        # Set under the lock: a write in progress finishes first, and every
        # write after checks the flag under the same lock, so none follows
        # the removal below.
        with self._lock:
            self._closed.set()
        beat = self._heartbeat
        if beat is not None and beat is not threading.current_thread():
            # It wakes on the flag at once; bounded all the same.
            beat.join(timeout=5.0)
        self._remove(self._record)
        self._remove(self._record.with_name(PROGRESS_RUN))

    def _write_record(self, stage: str, done: int, total: int) -> None:
        if self._record is None:
            return
        with self._lock:
            if self._closed.is_set():
                return
            self._shown = (stage, done, total, self._stage_started_at)
            self._flush()
            if self._heartbeat is None:
                # Started by the first record, so there is always one to
                # refresh. It holds this object weakly: a Progress dropped
                # without close() still stops it.
                self._heartbeat = threading.Thread(
                    target=_heartbeat_loop,
                    args=(weakref.ref(self), self._closed),
                    name="progress-heartbeat",
                    daemon=True,
                )
                self._heartbeat.start()

    def _beat(self) -> bool:
        """Rewrite the record as it stands with a fresh `updated_at`.

        False once closed, which ends the heartbeat. A failed write does not:
        a disk briefly full must not make a live run read dead (GK A R3).
        """
        with self._lock:
            if self._closed.is_set():
                return False
            self._flush()
            return True

    def _flush(self) -> None:
        # Under the lock: the record built from what it shows now, stamped now.
        stage, done, total, started_at = self._shown
        body = {
            "run": self._run_id,
            "stage": stage,
            "done": done,
            "total": total,
            "stage_started_at": started_at,
            "updated_at": time.time(),
        }
        self._write(self._record, json.dumps(body))

    def _write(self, path: Path, text: str) -> None:
        # A unique temporary file in the SAME directory, then os.replace:
        # atomic within one filesystem, so a reader never sees half a file.
        tmp = None
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp = tempfile.mkstemp(
                dir=path.parent, prefix=path.name + ".", suffix=".tmp"
            )
            with os.fdopen(fd, "w") as f:
                f.write(text)
            os.replace(tmp, path)
            # Written again: a later failure is news, and is logged again.
            self._write_failed = False
        except OSError as exc:
            # A live view: losing a write must not fail the run.
            if tmp is not None:
                self._remove(Path(tmp))
            if not self._write_failed:
                self._write_failed = True
                _log.warning("progress record %s not written: %s", path, exc)

    @staticmethod
    def _remove(path: Path) -> None:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass

    def _emits(self, done: int, total: int) -> bool:
        if done <= 1 or done >= total:
            return True
        step = max(1, int(total) // self.MAX_EVENTS_PER_STAGE)
        return done % step == 0


def _heartbeat_loop(ref, closed: threading.Event) -> None:
    # A module function, not a bound method: the thread must not keep its
    # Progress alive. `HEARTBEAT_S` is read on every beat.
    # Only close() or collection stops it: anything a beat raises is logged
    # and the next beat tries again (GK A R3).
    # The traceback is logged once per failure streak; a success re-arms it.
    failing = False
    while not closed.wait(HEARTBEAT_S):
        progress = ref()
        if progress is None:
            return
        try:
            if not progress._beat():
                return
            failing = False
        except Exception as exc:
            if not failing:
                failing = True
                _log.exception("progress heartbeat failed; beating on")
            else:
                _log.warning("progress heartbeat still failing: %r", exc)
        del progress


#: The instance every driver parameter defaults to: no callback, no stop.
NULL_PROGRESS = Progress()
