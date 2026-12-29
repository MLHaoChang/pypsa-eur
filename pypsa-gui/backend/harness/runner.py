"""The server-side harness runner (study harness issue 02, design §6.6).

Advances harness runs (task file version 3, `services/assistant_tasks.py`)
with no chat panel open: one worker thread, a lease per run, one action per
tick, woken by a job settling, a user resume or Continue, and a 60 s timer.

Explicit context (GK B, B1 option b). Each tick resolves the run's project as
its owner (ACL re-checked every tick), takes the project's own context
through `services.study.runner.base_context` (`hydrate_or_adopt`) and binds it
in a copied contextvars context: the four request bindings
(`PyPSAService.bind_request_scope`), the owner as acting user, the
runner-owned session `run:<task_id>` as the chat session,
`assistant_tasks.RUN_CONTEXT` and the harness-lock marker. The foreground's
active context is never read or moved.

Steps go through the ordinary dispatch path (`loop.dispatch_tool_call`:
admit, the confirmation gate, begin_step, the dispatcher, finish_step) on a
per-run helper thread. Before a carded call nobody has decided, the runner
issues nothing: it records `run.waiting`, goes `needs_user` and notifies.
A card is issued only when a decision is there: the user present
(`present`, its TTL starting then) or, in tests, a decision source passed to
the `Runner` (production passes none). The helper takes the project's
`mutation_lock` then `solver_state_lock` after the decision and before
begin_step, re-checks the project, owner and locks under them, and lets go
on `tool_running`: the handler runs on the tool executor and takes its own
locks, and no lock is held across a card wait or a job.
"""
from __future__ import annotations

import contextlib
import contextvars
import copy
import hashlib
import json
import logging
import math
import os
import re
import threading
import time
import uuid
from pathlib import Path

from fastapi import HTTPException

logger = logging.getLogger(__name__)

TICK_SECONDS = 60.0
HEARTBEAT_SECONDS = 30.0
LEASE_SECONDS = 90.0  # three heartbeats
RESTART_WINDOW_SECONDS = 3600.0
MAX_RESTARTS = 3  # within the window, then the run is paused (crash loop)
MAX_ERRORS = 2  # consecutive runner errors, then the run is paused
MAX_EMAILS = 10  # per run
SCAN_LIMIT = 200  # task files read per scan
LOCK_TIMEOUT_SECONDS = 5.0
SESSION_PREFIX = "run:"
NOTICE_STATES = ("needs_user", "completed", "failed", "paused")
_DRIVEN = ("running", "waiting_job", "needs_user")

# Model cost (design §6.5, GK B): EUR per million tokens, metered from the
# provider's own usage. Owner values; `PYPSA_GUI_MODEL_RATES_EUR` (JSON, the
# same shape) replaces the table, and an invalid one meters nothing.
DEFAULT_COST_EUR = 5.0
USAGE_KEYS = ("input_tokens", "cache_read_tokens", "cache_create_tokens", "output_tokens")
DEFAULT_RATES_EUR = {
    "claude-opus": {"input_tokens": 14.0, "cache_read_tokens": 1.4, "cache_create_tokens": 17.5, "output_tokens": 70.0},
    "claude-sonnet": {"input_tokens": 2.8, "cache_read_tokens": 0.28, "cache_create_tokens": 3.5, "output_tokens": 14.0},
    "claude-haiku": {"input_tokens": 0.93, "cache_read_tokens": 0.093, "cache_create_tokens": 1.16, "output_tokens": 4.6},
}
_STATE_WORDS = {"needs_user": "needs you", "completed": "completed", "failed": "failed", "paused": "is paused"}


class _Stop(Exception):
    def __init__(self, status, reason, **noted):
        super().__init__(reason)
        self.status, self.reason, self.noted = status, reason, noted  # `noted`: more fields of the run


def _tasks():
    from services import assistant_tasks
    return assistant_tasks


def _read(path):
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return None


def _task_path(path):
    """`path` resolved, refused (ValueError) unless it is a task file directly
    inside an `assistant_tasks` folder: the only files the runner drives or
    locks. Spelled as realpath plus a string prefix check, the form CodeQL
    reads as a py/path-injection sanitiser (see `site_service`)."""
    full = os.path.realpath(path)
    root = os.path.join(os.path.dirname(os.path.dirname(full)), "assistant_tasks")
    if not full.startswith(root + os.sep):
        raise ValueError(f"not a task file: {path}")
    if not full.endswith(".json"):
        raise ValueError(f"not a task file: {path}")
    return Path(full)


@contextlib.contextmanager
def _file_lock(path):
    """The lease's cross-process guard: an exclusive lock on a sidecar file."""
    from harness import durable
    path = _task_path(path)
    with durable.file_lock(path.with_name(path.name + ".lease"), timeout=LEASE_SECONDS):
        yield


def _update(path, change):
    """Read, change and save the task under the task lock; `change` returns
    False to leave the file as it is."""
    tasks = _tasks()
    with tasks._LOCK:
        task = _read(path)
        if task is None or not task.get("run"):
            return None
        if change(task) is False:
            return task
        tasks._save(Path(path), task)
        return task


def _args_hash(args):
    return hashlib.sha256(json.dumps(args, sort_keys=True, default=str).encode()).hexdigest()


# ── Model cost ───────────────────────────────────────────────────────────────


def rates():
    """The EUR rate table; raises ValueError for an invalid override."""
    raw = os.environ.get("PYPSA_GUI_MODEL_RATES_EUR")
    if not raw:
        return DEFAULT_RATES_EUR
    table = json.loads(raw)
    if not isinstance(table, dict) or not table:
        raise ValueError("the model rate table is not an object")
    for prefix, rate in table.items():
        if not isinstance(prefix, str) or not prefix or not isinstance(rate, dict) or set(rate) != set(USAGE_KEYS):
            raise ValueError("a model rate names every usage kind")
        for value in rate.values():
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
                raise ValueError("a model rate is a finite number of at least 0")
    return table


def _rate(model):
    table = rates()
    match = max((p for p in table if isinstance(model, str) and model.startswith(p)), key=len, default=None)
    if match is None:
        raise ValueError(f"no rate for model {model!r}")
    return table[match]


def _budget(task):
    from services import run_profiles
    run = task["run"]
    if "budget" not in run:
        try:
            limit = float(run_profiles.resolve(run["profile"]).get("budget", {}).get("cost_eur", DEFAULT_COST_EUR))
        except Exception:  # noqa: BLE001 — an unreadable profile limit is the default
            limit = DEFAULT_COST_EUR
        run["budget"] = {"limit": {"cost_eur": limit},
                         "used": {**{k: 0 for k in USAGE_KEYS}, "cost_eur": 0.0, "unmetered": False}}
    return run["budget"]


def budget_spent(task):
    budget = _budget(task)
    return budget["used"]["unmetered"] or budget["used"]["cost_eur"] >= budget["limit"]["cost_eur"]


def charge(path, usage, *models):
    """Meter one provider call on the run's model-cost budget, from the
    provider's usage only. A turn that went on with another model names both:
    its tokens are counted together, so each kind counts at the dearer price. An unknown model, a missing or invalid usage count
    or an invalid rate table fails closed: the budget counts as spent. A
    spent budget ends the run `needs_user` and nothing more is dispatched."""
    from harness import run_model

    def change(task):
        budget = _budget(task)
        used = budget["used"]
        try:
            rates = [run_model.rate(task, model) for model in models]
            rate = {key: max(r[key] for r in rates) for key in USAGE_KEYS}
            counts = {}
            for key in USAGE_KEYS:
                value = (usage or {}).get(key)
                if value is None and not any(rate.values()):
                    value = 0  # a model that costs nothing need not count its tokens
                if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                    raise ValueError(f"usage {key} is missing or invalid")
                counts[key] = value
        except ValueError:
            used["unmetered"] = True
        else:
            for key, value in counts.items():
                used[key] += value
            used["cost_eur"] = round(used["cost_eur"] + sum(counts[k] * rate[k] for k in USAGE_KEYS) / 1e6, 6)
        if budget_spent(task) and task["run"]["status"] in _DRIVEN:
            _stop_in(task, "needs_user", "budget")
    task = _update(path, change)
    return copy_budget(task)


def copy_budget(task):
    return json.loads(json.dumps(task["run"]["budget"])) if task and task["run"].get("budget") else None


def _stop_in(task, status, reason):
    run = task["run"]
    run["status"], run["reason"] = status, reason
    if status == "paused" and task["status"] not in ("cancelled", "completed"):
        task["status"] = "needs_review"


# ── Notices ──────────────────────────────────────────────────────────────────


def _plain(text, size):
    """Run titles in an email: one plain line, bounded, no markup."""
    text = re.sub(r"[\x00-\x1f\x7f<>]", " ", str(text or ""))
    return " ".join(text.split())[:size]


def _email_opted_in(path, task_id):
    """Q1 (GK B): only the envelope's own `notify.email` (issue 03's file)."""
    envelope = _read(Path(path).with_name(task_id + ".envelope.json"))
    return isinstance(envelope, dict) and (envelope.get("notify") or {}).get("email") is True


def set_waiting(run, kind, ref, since, *, reason=True, **fields):
    """The one writer of `run.waiting` (issue 21d), a pure change to `run` made
    inside its caller's own task update: `Runner._wait_for_user` (through
    `_update`) and `run_loops.data_request` (inside `_advance_run`'s locked
    update, so nothing nests an `_update` and `_LOCK` stays last). Waiting on
    the same `ref` already is no change (False). `since` is epoch seconds.
    `reason=False` keeps `run.reason` as it is: the data stop is a failed
    stage, resumed by its gate, not a runner stop."""
    if (run.get("waiting") or {}).get("ref") == ref and run["status"] == "needs_user":
        return False
    run["waiting"] = {"kind": kind, "ref": ref, "since": since, **fields}
    run["status"] = "needs_user"
    if reason:
        run["reason"] = "waiting_" + kind
    return True


def _notify(path):
    """One notice per run state change into needs_user, completed, failed or
    paused: an attention record, and an email when the deployment sends
    them and the user opted in (≤ 1 per change, ≤ 10 per run). The text is
    built here from fixed fields, never from model text or values. An ended
    agent loop sends its own notice (`loop_notice`, issue 25), once per ending."""
    from harness import loop_notice
    loop_notice.send_if_due(path)  # an ended agent loop: one notice (issue 25)
    pending = {}

    def change(task):
        run = task["run"]
        status = run["status"]
        if status not in NOTICE_STATES:
            if run.get("noticed") is None:
                return False
            run["noticed"] = None
            return
        if run.get("noticed") == status:
            return False
        run["noticed"] = status
        notices = run.setdefault("notices", [])
        notices.append({"kind": status, "at": time.time(), "channel": "app", "delivered": False})
        pending.update(seq=len(notices), status=status, task=json.loads(json.dumps(task)))
    _update(path, change)
    if not pending:
        return None
    task, status, seq = pending["task"], pending["status"], pending["seq"]
    if task["run"].get("reason") == "access":
        return status  # the owner no longer reaches the project: nothing names it to them
    from harness import attention
    items = _data_items(task["run"], status)
    from harness import run_handoff
    gaps = (run_handoff.gaps(task) or None) if status == "completed" else None  # HH-09A: the count only
    delivered = attention.run_notice(task["owner_id"], task["project_id"], task["task_id"], status, seq,
                                     data_items=items, gaps=gaps)
    emailed = _email(path, task, status, data_items=items, gaps=gaps)

    def mark(task):
        notices = task["run"].get("notices") or []
        if len(notices) < seq:
            return False
        notices[seq - 1]["delivered"] = delivered
        if emailed:
            notices.append({"kind": status, "at": time.time(), "channel": "email", "delivered": True})
    _update(path, mark)
    return status


def _data_items(run, status):
    """Owner decision SH21D-NOTICE-1 (count only): the number of items a data
    stop asks for, as the harness listed them, or None. The notice text,
    labels and params stay in the task view; no notice carries them."""
    waiting = run.get("waiting") or {}
    if status != "needs_user" or waiting.get("kind") != "data" or not isinstance(waiting.get("items"), list):
        return None
    return len(waiting["items"]) or None


def _owner_contact(task):
    """The run owner's account address, the project name and the run's link; None when any is missing."""
    from db.models import Project, User
    from db.session import SessionLocal
    from settings import get_settings
    with SessionLocal() as db:
        user = db.get(User, uuid.UUID(task["owner_id"]))
        project = db.get(Project, uuid.UUID(task["project_id"]))
        if user is None or project is None or not getattr(user, "email", None):
            return None
        address, name = user.email, project.name
    return address, name, f"{get_settings().public_base_url.rstrip('/')}/?project={task['project_id']}&run={task['task_id']}"


def _email(path, task, status, data_items=None, gaps=None):
    from services import email_service
    sent = sum(1 for n in task["run"].get("notices") or [] if n["channel"] == "email")
    if sent >= MAX_EMAILS or not email_service.get_status()["configured"] \
            or not _email_opted_in(path, task["task_id"]):
        return False
    contact = _owner_contact(task)
    if contact is None:
        return False
    address, name, link = contact
    words = _STATE_WORDS[status]
    # No run title: the model wrote it (criterion 11, no researched value in a mail).
    waits = f"It waits for data ({data_items} item{'s' if data_items != 1 else ''}).\n" if data_items else ""
    if gaps:
        waits += f"{gaps} part{'s' if gaps != 1 else ''} of the request not covered; the report names them.\n"
    body = (f"Your harness run {words}.\n\nProject: {_plain(name, 120)}\n"
            f"State: {status}\n{waits}\nOpen it: {link}\n")
    try:
        email_service.send_email(to=address, subject=f"PyPSA Studio: a harness run {words}", body_text=body,
                                 metadata={"kind": "harness_run", "task_id": task["task_id"], "state": status})
        return True
    except Exception:  # noqa: BLE001 — the in-app record stands; mail is best effort
        logger.warning("harness run %s: the notice email could not be sent", task["task_id"], exc_info=True)
        return False


# ── The runner ───────────────────────────────────────────────────────────────


def step_call_prefix(step_id) -> str:
    """The start of each call id the runner dispatches for step `step_id`
    (`Runner.dispatch`): the prefix, then `STEP_CALL_HEX` hex digits."""
    return f"run-{step_id}-"


STEP_CALL_HEX = 8


def is_step_call(call_id, step_id) -> bool:
    """`call_id` is one the runner dispatched for exactly step `step_id`
    (never a step whose id only starts with it: `case` is not `case-2`)."""
    return isinstance(call_id, str) and re.fullmatch(
        re.escape(step_call_prefix(step_id)) + f"[0-9a-f]{{{STEP_CALL_HEX}}}", call_id) is not None


def step_capture(tool_use_id, args, ctx):
    """Issue 07 B3b (GK B (33) A, C1-C2): the `write_guard` of a run's own
    solve step dispatched after its user card. Only the call that is this
    step (its call id, `solve_queue_enqueue`, its frozen args) runs under
    `solve_capture.requested(ctx)`, so the enqueue captures its input as an
    admitted solve does; any other call gets nothing. A capture is evidence,
    never an admission."""
    def guard(call_id, tool, call_args):
        from services import solve_capture
        if call_id != tool_use_id or tool != "solve_queue_enqueue" or call_args != args:
            return None
        return solve_capture.requested(ctx)
    return guard


class Runner:
    """One worker thread driving every harness run it holds the lease of.

    `decisions` is a test seam: a callable `(task_id, ref, args_hash)` that
    returns a decision ("approve", "deny") already made for a card the run
    would otherwise wait on, used once. The application's runner has none.
    """

    def __init__(self, instance=None, *, clock=time.time, decisions=None, agent_provider=None,
                 research_provider=None):
        self.instance = instance or f"{os.getpid()}:{uuid.uuid4().hex[:8]}"
        self.clock = clock
        self._decisions = decisions
        # Issue 04: the provider an agent turn streams from; None builds the
        # session's own (production). Tests pass a scripted one.
        self._agent_provider = agent_provider
        # Issue 09: the research turn's provider (a test seam; the app resolves
        # the run's own). Every research send goes through the reservation (SH-24).
        self._research_provider = research_provider
        self._wakeup = threading.Event()
        self._stopping = threading.Event()
        self._due = set()
        self._due_lock = threading.Lock()
        self._inflight = {}
        self._errors = {}
        self._present = {}
        self._cards = {}  # task id -> the live card a dispatch waits on (issue 08)
        self._thread = None
        self._last_scan = 0.0

    # lifecycle

    def start(self):
        self._stopping.clear()
        _tasks()._WAKE_LISTENERS.append(self.wake)
        self._thread = threading.Thread(target=self._loop, name="harness-runner", daemon=True)
        self._thread.start()

    def stop(self, timeout=5.0):
        self._stopping.set()
        self._wakeup.set()
        with contextlib.suppress(ValueError):
            _tasks()._WAKE_LISTENERS.remove(self.wake)
        if self._thread is not None:
            self._thread.join(timeout)

    def wake(self, path=None):
        if path is not None:
            try:
                _task_path(path)
            except ValueError:
                logger.warning("harness runner: wake for a path outside assistant_tasks refused")
                return
            with self._due_lock:
                self._due.add(Path(path))
        self._wakeup.set()

    def present(self, task_id):
        """The user opened the run: a card it waits on is issued now, its TTL
        starting at display, and decided on the run's own session. One live
        card per run: a card already live is dropped and issued again (issue
        08, GK B (4))."""
        from harness import session as harness_session
        self.drop_card(task_id)
        self._present[task_id] = self.clock() + harness_session.CONFIRMATION_TTL_SECONDS
        self.wake()

    def drop_card(self, task_id):
        """The user is no longer at the run's card (pause, stop, a re-issue):
        its token is revoked, so the waiting gate ends and the step stays to
        do, and nothing is issued live until the next `present`."""
        from harness import session as harness_session
        self._present.pop(task_id, None)
        session = harness_session.get_session(SESSION_PREFIX + task_id)
        if session is not None:
            session.revoke_confirmations()  # the run's own session holds only the run's cards
        self._cards.pop(task_id, None)

    def live_card(self, task_id):
        """The card a step of the run waits on while the user is there (issue
        08: the plan card shows it as today's Confirmation card), or None."""
        card = self._cards.get(task_id)
        return copy.deepcopy(card) if card and card["expires_at_epoch_ms"] > time.time() * 1000 else None

    def _loop(self):
        self.boot_sweep()
        while not self._stopping.is_set():
            self._wakeup.wait(HEARTBEAT_SECONDS)
            self._wakeup.clear()
            if self._stopping.is_set():
                return
            with self._due_lock:
                paths, self._due = self._due, set()
            if time.monotonic() - self._last_scan >= TICK_SECONDS:
                self._last_scan = time.monotonic()
                paths |= set(self.scan())
            paths |= {p for p, _ in self._inflight.values()}
            for path in sorted(paths):
                try:
                    self.tick(path)
                except Exception:  # noqa: BLE001 — one run's fault never stops the others
                    logger.exception("harness runner: tick on %s failed", path)

    def scan(self):
        """Every run the runner may drive: reads task files only, never a
        network, at most SCAN_LIMIT of them."""
        from harness import run_revise
        # 07d (GK B (64) D1): a completed run with a draft to make is scanned too,
        # so a lost wake or a lease held elsewhere never strands the request.
        return [path for path, task in self._runs()
                if task["run"].get("status") in _DRIVEN or run_revise.due(task)]

    def _runs(self):
        """Every run file with its record, at most SCAN_LIMIT task files read."""
        from db.models import Project
        from db.session import SessionLocal
        from services import project_registry
        found = []
        try:
            with SessionLocal() as db:
                folders = [project_registry.project_dir(p) / "assistant_tasks" for p in db.query(Project).all()]
        except Exception:  # noqa: BLE001 — no database, no runs to find this round
            logger.exception("harness runner: the project scan failed")
            return found
        read = 0
        for folder in folders:
            for path in sorted(folder.glob("*.json")) if folder.is_dir() else ():
                if path.name.endswith(".envelope.json"):
                    continue
                read += 1
                if read > SCAN_LIMIT:
                    return found
                task = _read(path)
                if task and task.get("version") == 3 and task.get("run"):
                    found.append((path, task))
        return found

    def boot_sweep(self):
        """Restart reconciliation at boot (issue 24, GK B): a model send
        another boot left open settles `uncertain` at its hold's bound; an
        engine step past its deadline settles `timed_out` (issue 05 H2), only
        where this instance holds the lease or the lease has lapsed."""
        from harness import continuation, send_reservation
        runs = self._runs()
        paths = [path for path, task in runs if send_reservation.has_open_holds(task["run"])]
        swept = send_reservation.sweep(paths, boot=self.instance, now=self.clock())
        for path, task in runs:
            for step in task.get("steps", []):
                if step.get("status") == "waiting" and (step.get("job") or {}).get("kind") == "engine":
                    ticket = (task["task_id"], step["id"], step.get("attempt_id"))
                    swept += continuation.expire_engine(path, ticket, instance=self.instance, now=self.clock(),
                                                        lapsed_ok=True)
            from harness import run_eh, run_explore
            swept += run_explore.expire(path, boot=self.instance, clock=self.clock)  # E10
            # Issue 07 B3a: a waiting EH study lost with the restart settles uncertain, its
            # reservation kept whole; one with a live lease elsewhere is left to its holder.
            swept += run_eh.recover(path, None, instance=self.instance, now=self.clock(), lapsed_ok=True)
            from harness import run_ic
            swept += run_ic.recover(path, None, instance=self.instance, now=self.clock(), lapsed_ok=True)
            from harness import run_revise
            if any(r.get("status") == "drafting" for r in run_revise.rows(task)):
                swept += run_revise.recover(path, boot=self.instance, now=self.clock())  # 07d: a draft lost with a boot
        return swept

    # one tick

    def tick(self, path):
        """At most one action on one run; returns what it did."""
        path = Path(path)
        task = _read(path)
        run = (task or {}).get("run")
        if not task or task.get("version") != 3 or not run:
            return "not_a_run"
        task_id = task["task_id"]
        flight = self._inflight.get(task_id)
        if flight is not None and flight[1].is_alive():
            self._heartbeat(path)
            return "dispatching"
        self._inflight.pop(task_id, None)
        if run["status"] == "needs_user" and not run.get("waiting"):
            self._sync_hold(task)
            _notify(path)
            return "needs_user"  # a failed gate or a stop: only the user's resume goes on
        from harness import run_revise
        if run_revise.due(task):
            return self._revise(path, task)  # 07d: before the idle return, never through _act (D2)
        if run["status"] not in _DRIVEN:
            self._let_go(task)
            _notify(path)
            return "idle"
        lease = self._lease(path)
        if lease is None:
            return "leased_elsewhere"
        try:
            did = self._act(path, task, lease == "takeover")
            self._errors.pop(task_id, None)
        except _Stop as stop:
            def stopped(t, stop=stop):
                _stop_in(t, stop.status, stop.reason)
                t["run"].update(stop.noted)
            _update(path, stopped)
            did = stop.reason
        except Exception:  # noqa: BLE001
            logger.exception("harness runner: run %s errored", task_id)
            self._errors[task_id] = self._errors.get(task_id, 0) + 1
            if self._errors[task_id] >= MAX_ERRORS:
                _update(path, lambda t: _stop_in(t, "paused", "runner_errors"))
            did = "error"
        self._sync_hold(_read(path))
        _notify(path)
        return did

    def _lease(self, path):
        """Take or renew the run's lease: None when another instance holds a
        live one, "takeover" when this instance takes it from a lapsed holder.
        Atomic across processes (the sidecar file lock) and threads (the task
        lock); `lease_until` is wall time in the file, one clock for all."""
        result = {}

        def change(task):
            runner = task["run"].setdefault("runner", {"restarts": 0, "restart_times": []})
            now = self.clock()
            holder = runner.get("lease_owner")
            if holder not in (None, self.instance) and runner.get("lease_until", 0) > now:
                return False
            takeover = holder not in (None, self.instance)
            runner.update(lease_owner=self.instance, lease_until=now + LEASE_SECONDS, heartbeat_at=now, last_tick=now)
            if takeover:
                runner["restarts"] = runner.get("restarts", 0) + 1
                runner["restart_times"] = [t for t in runner.get("restart_times", [])
                                           if now - t < RESTART_WINDOW_SECONDS] + [now]
            result["lease"] = "takeover" if takeover else "held"
        with _file_lock(path):
            _update(path, change)
        return result.get("lease")

    def _heartbeat(self, path):
        def change(task):
            runner = task["run"].get("runner") or {}
            if runner.get("lease_owner") != self.instance:
                return False
            now = self.clock()
            runner.update(lease_until=now + LEASE_SECONDS, heartbeat_at=now)
        with _file_lock(path):
            _update(path, change)

    def _let_go(self, task):
        from services import harness_locks
        if task:
            harness_locks.release(task["project_id"], task["task_id"])

    def _sync_hold(self, task):
        """The project stays held while an effectful step of the run is
        dispatching, running or waiting on its job; otherwise it is let go."""
        if not task:
            return
        flight = self._inflight.get(task["task_id"])
        busy = (flight is not None and flight[1].is_alive()) or (
            task["run"]["status"] in _DRIVEN and any(
                s["status"] in ("running", "waiting") and _tasks()._effectful(s["tool"]) for s in task["steps"]))
        if not busy:
            self._let_go(task)

    # context

    def _context(self, task):
        """The run's project as its owner sees it, and its own context.
        A lost owner or ACL stops the run: `access`, no effect."""
        from db.models import User
        from db.session import SessionLocal
        from services import project_registry
        from services.study.runner import base_context
        with SessionLocal() as db:
            user = db.get(User, uuid.UUID(task["owner_id"]))
            if user is None or user.status != "active":
                raise _Stop("needs_user", "access")
            try:
                row = project_registry.resolve_project(db, user, task["project_id"])
            except HTTPException:
                raise _Stop("needs_user", "access") from None
            ctx = base_context(row)
            return ctx, project_registry.registry_key(row)

    @contextlib.contextmanager
    def _bound(self, task, ctx, slot):
        """Bind the run's context, owner and session in the current
        (copied) contextvars context."""
        from harness import eventlog, run_model
        from harness import session as harness_session
        from services import chat_tools, harness_locks
        from services.pypsa_service import PyPSAService
        session, created = harness_session.get_or_create_session_reporting(
            SESSION_PREFIX + task["task_id"], owner_user_id=task["owner_id"])
        if session.owner_user_id != task["owner_id"]:
            raise _Stop("needs_user", "access")  # a session of that name that is not the owner's
        if created:
            eventlog.resume(session)  # the run's conversation, rebuilt from its log
        session.task_id = task["task_id"]
        session.lease_holder = self.instance  # issue 21c (G4): a planned write is used under this lease
        scope = PyPSAService.bind_request_scope(ctx, slot, f"run-scratch:{task['task_id']}")
        chat_tools.set_acting_user(task["owner_id"])
        chat_tools.set_acting_session(None)
        chat_tools.set_chat_session(session)
        run_model.bind(session, task)
        run_token = _tasks().RUN_CONTEXT.set(ctx)
        lock_token = harness_locks.enter_run(task["task_id"])
        try:
            yield session
        finally:
            harness_locks.leave_run(lock_token)
            _tasks().RUN_CONTEXT.reset(run_token)
            PyPSAService.reset_request_scope(scope)

    def recheck(self, task_id, path, ctx):
        """Under the project's locks, before begin_step (GK B condition 3):
        the context is still the run's project, the owner still reaches it,
        no other user's edit lock and no other run's hold."""
        from db.models import User
        from db.session import SessionLocal
        from services import harness_locks, project_registry
        task = _read(path)
        if not task or task["task_id"] != task_id or str(ctx.project_uuid) != task["project_id"]:
            return False
        try:
            with SessionLocal() as db:
                user = db.get(User, uuid.UUID(task["owner_id"]))
                if user is None or user.status != "active":
                    return False
                project_registry.resolve_project(db, user, task["project_id"])
        except HTTPException:
            return False
        if harness_locks.holder(ctx.project_uuid) not in (None, task_id):
            return False
        return _tasks()._may_write(task)

    def _act(self, path, task, takeover):
        ctx, slot = self._context(task)

        def bound():
            with self._bound(task, ctx, slot) as session:
                if takeover:
                    self._recover(path, ctx)
                else:  # H2: a waiting engine step whose follower died is followed again, or expires
                    from harness import run_eh, run_loops
                    run_loops.recover_engines(path, ctx, instance=self.instance, now=self.clock())
                    run_eh.recover(path, ctx, instance=self.instance, now=self.clock())  # issue 07 B3a
                    from harness import run_ic
                    run_ic.recover(path, ctx, instance=self.instance, now=self.clock())  # study harness 14
                from harness import run_report
                run_report.settle(path, ctx)  # issue 07: the run's report job, once it ended
                from services import run_actions
                run_actions.settle(path, ctx)  # study harness 10a: the run's campus job, once it ended
                return self._step(path, ctx, session)
        return contextvars.copy_context().run(bound)

    def _decision(self, task, ref, args):
        """A decision for the card `ref` waits on: "live" while the user is
        present, else one the test seam already holds, else None."""
        if self._present.get(task["task_id"], 0) > self.clock():
            return "live"
        if self._decisions is not None:
            return self._decisions(task["task_id"], ref, None if args is None else _args_hash(args))
        return None

    def _wait_for_user(self, path, kind, ref, envelope_refused=False):
        def change(task):
            extra = {"envelope_refused": True} if envelope_refused else {}  # the envelope said no: a card only
            if not set_waiting(task["run"], kind, ref, self.clock(), **extra):
                return False
        _update(path, change)

    def _go_on(self, path):
        def change(task):
            run = task["run"]
            if run["status"] != "needs_user" or not run.get("waiting"):
                return False
            run["status"], run["waiting"] = "running", None
            run.pop("reason", None)
        _update(path, change)

    def _step(self, path, ctx, session):
        from harness import research, run_explore, run_loops
        from services import run_envelope, run_profiles
        tasks = _tasks()
        taken = {}

        def decide(task, ref, args):
            if ref not in taken:
                taken[ref] = self._decision(task, ref, args)
            return taken[ref]
        task = _read(path)
        run = task["run"]
        if task["status"] == "cancelled" or run["status"] not in _DRIVEN:
            return "idle"
        if budget_spent(task):
            raise _Stop("needs_user", "budget")
        if run_envelope.lapsed(path) and run_envelope.end(path, "expired", "expires_at"):
            raise _Stop("paused", "envelope_expired")  # issue 03: nothing re-grants itself
        if run_explore.advance(path, boot=self.instance, clock=self.clock):
            task = _read(path)  # issue 06: each case judged on its own gate; a failed case never stops the run
            run = task["run"]
        if any(s["status"] == "uncertain" and not s.get("judged_by") for s in task["steps"]):
            raise _Stop("needs_user", "uncertain")
        if not tasks._may_write(task):
            raise _Stop("needs_user", "locked")
        if run["status"] == "needs_user":
            waiting = run["waiting"]
            if waiting.get("kind") == "research_confirm":
                return "waiting"  # issue 09: only the research card's Confirm or Reject goes on
            step = tasks._next(task)
            args = tasks._resolve(step["args"], task["steps"]) if step and step["id"] == waiting["ref"] else None
            decision = decide(task, waiting["ref"], args)
            stage = waiting["ref"] in run_profiles.STAGES
            # Issue 03: an envelope granted meanwhile goes on for what it covers.
            inside = not waiting.get("envelope_refused") and (
                (run_envelope.live(path) and not run_envelope.stage_card_is_users(path, waiting["ref"])) if stage else
                bool(step) and step["id"] == waiting["ref"] and run_envelope.covers(path, step["tool"]))
            if not inside and (decision is None or (decision == "live" and stage)):
                return "waiting"  # a stage's Continue comes only from the plan card (COP-1)
            self._go_on(path)
        if run["status"] == "waiting_job":
            _update(path, lambda t: t["run"].update(status="running"))
        tasks._advance_run(path, ctx)
        task = _read(path)
        run = task["run"]
        if run["status"] != "running":
            return run["status"]
        if run_loops.due(task):
            self._model(task)
            return self._agent_round(path, ctx, session, task)
        if research.due(task):
            if research.granted(path):
                self._research_model(task)
            return self._research_turn(path, ctx, session, task)
        if run_explore.due(task):
            self._model(task)
            return self._explore_turn(path, ctx, session, task)
        if task["status"] == "paused_at_card":
            card = task["pause"]["card"]
            decision = decide(task, card, None)
            crossed = None if decision == "approve" else run_envelope.cross(session, path, card, ctx)
            if decision == "approve" or crossed == "crossed":
                tasks.continue_at_card(session, task["task_id"])
                self.wake(path)
                return "continued"
            if crossed in run_envelope.PAUSING:
                self._envelope_refused(path, {"id": card})  # drift, a stale brief, expiry: pause, not wait
                return "paused"
            self._wait_for_user(path, "card", card, envelope_refused=crossed is not None)
            return "waiting"
        step = tasks._next(task)
        if step is None:
            return "idle"
        if step.get("engine") and step["status"] == "pending":
            return run_loops.start_engine(path, ctx, step, instance=self.instance)
        if step.get("native") and step["status"] == "pending":
            # Issue 07: the report job (strict, charged to the run under this lease)
            # and the hand-off read-back are the runner's own, never a chat call.
            from harness import run_handoff, run_report
            from services import run_actions
            if run_actions.is_action(step):  # study harness 10a: the closed native-action registry
                approved = None
                if run_actions.needs_card(step):  # GK B (36) F1: the campus run's own card
                    decision = decide(task, step["id"], None)
                    if decision == "live":
                        return self._native_card(path, ctx, session, task, step)
                    if decision != "approve":
                        self._wait_for_user(path, "card", step["id"])
                        return "waiting"
                    approved = (run_actions.approval_card(step) or {}).get("digest")
                return run_actions.start(path, ctx, step, instance=self.instance, approved=approved)
            if step["native"] == "report":
                self._model(task, run_report.provider_for)
                return run_report.start(path, ctx, step, instance=self.instance)
            return run_handoff.run_step(path, ctx, step)
        if step["status"] == "waiting":
            self._hold_if_effectful(task, step)
            _update(path, lambda t: t["run"].update(status="waiting_job") if t["run"]["status"] == "running" else False)
            return "waiting_job"
        if step["status"] == "running":
            return "running"  # the chat runs it
        if step["status"] != "pending":
            raise _Stop("needs_user", "step_" + step["status"])
        args = tasks._resolve(step["args"], task["steps"])
        if run_explore.check_step(task, step, args) is not None:
            raise _Stop("needs_user", "explore_args")  # E1: only the args harness code built from run.cases
        decision = None
        if self._policy(session, step["tool"], args) != "none":
            decision = decide(task, step["id"], args)
            if decision is None and run_envelope.covers(path, step["tool"]):
                decision = "envelope"  # the envelope decides at dispatch; a refusal waits for the user
            if decision is None:
                self._wait_for_user(path, "card", step["id"])
                return "waiting"
        if not tasks.claim_step(path, step["id"], session.session_id):
            return "claimed_elsewhere"
        context = contextvars.copy_context()
        thread = threading.Thread(target=context.run, args=(self.dispatch, path, ctx, session, step, args, decision),
                                  name=f"harness-run-{task['task_id'][:8]}", daemon=True)
        self._inflight[task["task_id"]] = (path, thread)
        thread.start()
        return "dispatched"

    def _native_card(self, path, ctx, session, task, step):
        """GK B (36) F1: a native action that writes waits on its own
        Confirmation card (`run_actions.approval_card`), issued on the run's
        session while the user is there, as a chat step's card is. On the
        user's approval it runs with that card's digest, which dispatch
        compares with the frozen record's; anything else leaves it to do."""
        from services import run_actions
        edit_card = run_actions.approval_card(step)
        if edit_card is None and run_actions.pick_card(step) is not None:
            return self._pick_card(path, session, task, step)  # S-B2c (Q1 = A): pick first
        if edit_card is None:
            return run_actions.start(path, ctx, step, instance=self.instance)  # stops on the unfrozen reason

        def approved(_ticked):
            run_actions.start(path, ctx, step, instance=self.instance, approved=edit_card["digest"])

        # GK B (37) W1: a deny stops the step for the user; no new card while they are there.
        return self._card(path, session, task, step, args={"digest": edit_card["digest"]},
                          shown={"edit_card": edit_card}, call=f"native-{step['id']}", on_approve=approved,
                          denied="the user denied the campus study's card")

    def _pick_card(self, path, session, task, step):
        """S-B2c (GK B (60) Q1 = A): the shipped cases' pick card, a change-set
        shaped card whose ticks are the LP cases to solve. On approval the pick
        is checked and written under the run's lease (`run_shipped_engine.pick`),
        which freezes the step anew; the next tick shows its approval card. A
        refused pick stops the step with its own kind; nothing runs."""
        from harness import run_shipped, run_shipped_engine
        from services import run_actions
        card = run_actions.pick_card(step)

        def approved(ticked):
            try:
                run_shipped_engine.pick(path, step["id"], ticked, card["digest"], self.instance)
            except run_shipped.ShippedError as exc:
                if exc.kind != "shipped_pick_closed":  # a step that moved on is left as it is
                    run_actions._stop(path, step["id"], exc.kind, str(exc))

        args = {"digest": card["digest"], "tool_use_ids": [i["tool_use_id"] for i in card["items"]],
                "pick_max": card["pick_max"]}
        return self._card(path, session, task, step, args=args, shown={"change_set": card},
                          call=f"native-pick-{step['id']}", on_approve=approved,
                          denied="the user denied the shipped cases' pick card")

    def _card(self, path, session, task, step, *, args, shown, call, on_approve, denied):
        """A native step's card on the run's session: issued and audited, then
        answered on a helper thread. An approval calls `on_approve(ticked)`
        (the card's ticks, None when it has none); a deny stops the step."""
        from harness import approvals
        from harness import session as harness_session
        from services import run_actions
        task_id = task["task_id"]
        call_id = f"{call}-{uuid.uuid4().hex[:8]}"
        tier = "write"
        pc = session.issue_confirmation(tool_name=step["tool"], args=args, safety_tier=tier)
        if not approvals.asked(session, call_id=call_id, tool=step["tool"], tier=tier, token=pc.token):
            session.withdraw_confirmation(pc.token)  # a card nobody can audit is never shown
            raise _Stop("needs_user", "approval_unavailable")
        self._cards[task_id] = {
            "tool_use_id": call_id, "tool_name": step["tool"], "args": args,
            "safety_tier": tier, "confirmation_token": pc.token,
            "ttl_seconds": harness_session.CONFIRMATION_TTL_SECONDS, **shown,
            "session_id": session.session_id,
            "expires_at_epoch_ms": time.time() * 1000 + harness_session.CONFIRMATION_TTL_SECONDS * 1000}
        self._wait_for_user(path, "card", step["id"])

        def wait():
            try:
                decision = session.wait_for_decision(pc.token)
                ticked = (getattr(session, "confirmation_ticks", None) or {}).pop(pc.token, None)
                outcome, by = {"approve": ("approved", "user"), "deny": ("rejected", "user"),
                               "expired": ("expired", "ttl"), "aborted": ("aborted", "session"),
                               "revoked": ("revoked", "system")}.get(decision, ("unavailable", "system"))
                recorded = approvals.decided(session, call_id=call_id, tool=step["tool"], tier=tier,
                                             outcome=outcome, by=by)
                if (self._cards.get(task_id) or {}).get("confirmation_token") == pc.token:
                    self._cards.pop(task_id, None)
                if decision == "approve" and recorded:
                    self._go_on(path)
                    on_approve(ticked)
                elif decision == "deny":
                    run_actions._stop(path, step["id"], "confirmation_denied", denied)
            except Exception:  # noqa: BLE001 — a card that errors leaves the step to do, never run
                logger.exception("harness runner: the card of %s on %s errored", step["id"], task_id)
            finally:
                self.wake(path)
        context = contextvars.copy_context()
        thread = threading.Thread(target=context.run, args=(wait,), name=f"harness-card-{task_id[:8]}", daemon=True)
        self._inflight[task_id] = (path, thread)
        thread.start()
        return "waiting"

    def _agent_round(self, path, ctx, session, task):
        """An input-loop round (issue 04) on a helper thread, as a step's
        dispatch: the tick keeps the lease alive while the model works, and
        the project is the run's until the round ends."""
        from harness import run_loops
        from services import harness_locks
        harness_locks.hold(task["project_id"], task["task_id"])
        task_id = task["task_id"]

        def round_():
            from harness import send_reservation
            session.reset_turn_undo()  # the round is one undo step, as a chat turn is
            try:
                run_loops.run_round(path, ctx, session, provider=self._round_provider(path, session),
                                    recheck=lambda: self.recheck(task_id, path, ctx))
            except Exception:  # noqa: BLE001 — a round that errors ends the loop; never retried unattended
                logger.exception("harness runner: input-loop round of %s errored", task_id)
                run_loops.end(path, "error")
            finally:
                try:
                    send_reservation.close_open(path, boot=self.instance)
                except Exception:  # noqa: BLE001 — a ledger fault never keeps the runner from waking
                    logger.exception("harness runner: closing the sends of %s failed", task_id)
                self.wake(path)
        context = contextvars.copy_context()
        thread = threading.Thread(target=context.run, args=(round_,), name=f"harness-l1-{task_id[:8]}", daemon=True)
        self._inflight[task_id] = (path, thread)
        thread.start()
        return "l1_round"

    def _model(self, task, provider_for=None):
        """Before a step that calls a model: the run's own can be used, else
        the run stops here, before anything is sent, and says why."""
        from harness import run_model
        from harness.providers import wiring
        if provider_for is None and self._agent_provider is None:
            provider_for = wiring._provider_for_profile
        try:
            return run_model.usable(task, provider_for)
        except run_model.ModelUnusableError as exc:
            raise _Stop("needs_user", exc.reason, model_problem=exc.cause) from None

    def _research_model(self, task):
        """As `_model`; a model without web search is asked nothing, so it
        only has to be there (`research` then lists the values it misses)."""
        from harness import run_model
        from harness.providers import research, wiring
        try:
            if research.web_research(run_model.resolve(task)) is not None:
                run_model.usable(task, None if self._research_provider or self._agent_provider
                                 else wiring._provider_for_profile)
        except run_model.ModelUnusableError as exc:
            raise _Stop("needs_user", exc.reason, model_problem=exc.cause) from None

    def _round_provider(self, path, session):
        """The provider an agent round streams from, always behind the send
        reservation (issue 24): with the durable budget mode on every send
        reserves first; off, run sends pass straight through and only
        research (`send_reservation.research()`) is reserved."""
        from harness import send_reservation
        inner = self._agent_provider
        if inner is None:
            from harness import run_model
            from harness.providers import wiring
            run_model.bind(session, _read(path))  # as it is now, not as the tick read it
            inner, _ = wiring._provider_for_profile(wiring._resolve_turn_profile(session))
            if inner is None:
                return None  # the loop reports the missing provider; nothing is sent
        return send_reservation.ReservingProvider(inner, path, boot=self.instance, clock=self.clock)

    def _research_turn(self, path, ctx, session, task):
        """The stage's research turn (issue 09) on a helper thread, as an
        input-loop round: once per stage, never inside a loop round."""
        from harness import research
        from services import harness_locks
        harness_locks.hold(task["project_id"], task["task_id"])
        task_id = task["task_id"]
        stage = task["run"]["stage"]

        def turn():
            from harness import send_reservation
            try:
                # Research(Reserving(base)) (GK B Q3): every research send is held
                # under scope "research" before it goes out; a refusal ends the turn.
                instance, clock = self.instance, self.clock
                research.run_for(path, session, stage=stage, boot=instance, clock=clock,
                                 provider=self._research_provider,
                                 reserving=lambda inner: send_reservation.ReservingProvider(
                                     inner, path, boot=instance, clock=clock))
            except Exception:  # noqa: BLE001 — a research turn that errors lists its gaps; never retried
                logger.exception("harness runner: research turn of %s errored", task_id)
                research.failed(path, stage, boot=self.instance, clock=self.clock)
            finally:
                try:
                    send_reservation.close_open(path, boot=self.instance)
                except Exception:  # noqa: BLE001 — a ledger fault never keeps the runner from waking
                    logger.exception("harness runner: closing the research sends of %s failed", task_id)
                self.wake(path)
        context = contextvars.copy_context()
        thread = threading.Thread(target=context.run, args=(turn,), name=f"harness-rs-{task_id[:8]}", daemon=True)
        self._inflight[task_id] = (path, thread)
        thread.start()
        return "research"

    def _explore_turn(self, path, ctx, session, task):
        """The explore stage's one proposal turn (issue 06) on a helper
        thread, as a research turn: once per stage, never retried."""
        from harness import run_explore
        from services import harness_locks
        harness_locks.hold(task["project_id"], task["task_id"])
        task_id = task["task_id"]

        def turn():
            from harness import send_reservation
            session.reset_turn_undo()
            try:
                run_explore.run_turn(path, ctx, session, provider=self._round_provider(path, session),
                                     recheck=lambda: self.recheck(task_id, path, ctx),
                                     boot=self.instance, clock=self.clock)
            except Exception:  # noqa: BLE001 — a turn that errors is recorded; its admitted cases still run
                logger.exception("harness runner: explore turn of %s errored", task_id)
                run_explore.failed_turn(path, boot=self.instance, clock=self.clock)
            finally:
                try:
                    send_reservation.close_open(path, boot=self.instance)
                except Exception:  # noqa: BLE001 — a ledger fault never keeps the runner from waking
                    logger.exception("harness runner: closing the explore sends of %s failed", task_id)
                self.wake(path)
        context = contextvars.copy_context()
        thread = threading.Thread(target=context.run, args=(turn,), name=f"harness-ex-{task_id[:8]}", daemon=True)
        self._inflight[task_id] = (path, thread)
        thread.start()
        return "explore"

    def _revise(self, path, task):
        """07d: draft one requested report revision of a completed run, on a
        helper thread under the run's lease. It never changes `run.status`,
        never goes through `_act`'s recovery (which may pause a run) and takes
        no project hold (GK B (64) D2, D3); every fault ends the row, not the
        run."""
        from harness import run_revise
        task_id = task["task_id"]
        if self._lease(path) is None:
            return "leased_elsewhere"
        try:
            run_revise.recover(path, boot=self.instance, now=self.clock())
            from harness import send_reservation
            send_reservation.reconcile(path, boot=self.instance, now=self.clock())
            row = run_revise.claim(path, boot=self.instance, clock=self.clock)
        except Exception:  # noqa: BLE001 — a ledger fault leaves the request for the next tick
            logger.exception("harness runner: claiming a revision draft of %s failed", task_id)
            return "error"
        if row is None:
            return "idle"
        project_dir = Path(path).parent.parent

        def turn():
            from harness import send_reservation
            try:
                ctx, slot = self._context(task)
                with self._bound(task, ctx, slot) as session:
                    try:
                        self._model(task)
                    except _Stop as stop:  # the draft says so; the completed run stays as it is
                        run_revise.no_model(path, project_dir, row, self.instance, stop.reason)
                        return
                    run_revise.run_turn(path, project_dir, row, provider=self._revision_provider(path, session),
                                        model=getattr(session, "model", None), boot=self.instance)
            except BaseException:  # noqa: BLE001 — a lost owner or any fault refuses the draft, never the run
                logger.exception("harness runner: the revision draft of %s errored", task_id)
                run_revise.failed(path, project_dir, row, self.instance)
            finally:
                try:
                    send_reservation.close_open(path, boot=self.instance)
                except Exception:  # noqa: BLE001 — a ledger fault never keeps the runner from waking
                    logger.exception("harness runner: closing the draft send of %s failed", task_id)
                self.wake(path)
        context = contextvars.copy_context()
        thread = threading.Thread(target=context.run, args=(turn,), name=f"harness-rv-{task_id[:8]}", daemon=True)
        self._inflight[task_id] = (path, thread)
        thread.start()
        return "revise"

    def _revision_provider(self, path, session):
        """The run's own provider behind a `revision` reservation (07d): held
        in EUR whatever the durable budget mode."""
        from harness import run_revise, send_reservation
        inner = self._agent_provider
        if inner is None:
            from harness import run_model
            from harness.providers import wiring
            run_model.bind(session, _read(path))  # as it is now, not as the tick read it
            inner, _ = wiring._provider_for_profile(wiring._resolve_turn_profile(session))
            if inner is None:
                return None
        return send_reservation.ReservingProvider(inner, path, boot=self.instance, scope=run_revise.SCOPE,
                                                  clock=self.clock)

    def _hold_if_effectful(self, task, step):
        from services import harness_locks
        if _tasks()._effectful(step["tool"]):
            harness_locks.hold(task["project_id"], task["task_id"])

    def _policy(self, session, tool, args=None):
        """The card policy the dispatch path will apply (Guided: every write
        and run is carded, COP-1)."""
        from harness import confirm, edit_card, loop, restrictions
        tier = loop._tool_tier(session, tool)
        guided = tool not in confirm.GUIDED_UNCARDED or (tier != "read" and edit_card.is_edit(tool))
        try:
            mode = (restrictions.capture(session, tool, args) or {}).get("mode", "standard")
            policy = confirm.confirmation_policy(tier, guided=guided, restriction_mode=mode)
        except Exception:  # noqa: BLE001 — an unreadable rule asks the user
            return "user"
        return "none" if policy == "policy" else policy

    def dispatch(self, path, ctx, session, step, args, decision):
        """One step through the ordinary dispatch path, on this helper thread
        (its contextvars copied from the bound tick)."""
        from harness import eventlog, loop
        task_id = session.task_id
        tool_use_id = f"{step_call_prefix(step['id'])}{uuid.uuid4().hex[:STEP_CALL_HEX]}"
        locks = contextlib.ExitStack()
        refused = []
        before = []  # the project's fingerprint under this step's locks, before it runs
        admitted = {}  # its whole input identity, which a covered write compares at pickup (issue 22)
        receipts = []  # a covered write's after-identity, captured under the write's own locks

        def take_locks(*_):
            if not ctx.mutation_lock.acquire(timeout=LOCK_TIMEOUT_SECONDS):
                refused.append("busy")
                return False
            locks.callback(ctx.mutation_lock.release)
            locks.enter_context(ctx.solver_state_lock)
            if not self.recheck(task_id, path, ctx):
                refused.append("recheck")
                locks.close()
                return False
            self._hold_if_effectful(_read(path), step)  # decided: the project is the run's until the step ends
            if _tasks()._effectful(step["tool"]):
                from services import run_envelope
                admitted.clear()
                fingerprint, reason = run_envelope.chain_head(path, ctx, read=admitted)
                before[:] = [fingerprint]
                if reason and decision is None:
                    # Uncarded, so the envelope never admits it: a change the chain never saw stops it
                    # here (issue 03). An envelope's own step is refused by its admission instead.
                    run_envelope.refused_before_gate(path, tool_use_id, step["tool"], reason)
                    refused.append("envelope")
                    locks.close()
                    return False
            return True

        from services import run_envelope
        # Issue 22: an envelope-admitted write of a covered shape compares and writes inside the
        # project's lock on the worker, and settles only from its own call's receipt.
        covered = decision == "envelope" and step["tool"] in run_envelope.ATOMIC_TOOLS

        def write_guard(call_id, tool, call_args):
            if call_id != tool_use_id or tool not in run_envelope.ATOMIC_TOOLS:
                return None
            return run_envelope.admitted_write(session, path, ctx, call_id=call_id, tool=tool,
                                               expected=dict(admitted), receipts=receipts,
                                               recheck=lambda: self.recheck(task_id, path, ctx))

        results = []
        carded, ran, errors = [], [], []
        session.reset_turn_undo()  # each runner step is its own undo step, as a chat turn is
        session._turn_in_flight = True
        session.run_step_call = tool_use_id  # the harness's own step (the case tool's admission, SH-14)
        try:
            if decision is None and not take_locks():
                return
            session.decision_guard = None if decision is None else take_locks
            if covered:
                session.write_guard = write_guard
            elif decision in ("approve", "live") and step["tool"] == "solve_queue_enqueue":
                session.write_guard = step_capture(tool_use_id, args, ctx)
            eventlog.message(session, {"role": "assistant", "content": [
                {"type": "tool_use", "id": tool_use_id, "name": step["tool"], "input": args}]})
            frames = loop.dispatch_tool_call(session, {"id": tool_use_id, "name": step["tool"], "input": args},
                                             results, turn_ctx=ctx, guided=True)
            for kind, payload in frames:
                eventlog.record(session, "runner/frame", frame=kind, step=step["id"], tool_use_id=tool_use_id,
                                **({"error_kind": payload["error_kind"]} if payload.get("error_kind") else {}))
                if kind == "tool_error":
                    errors.append(payload.get("error_kind"))
                if kind == "tool_pending_confirmation":
                    carded.append(step["id"])
                    if decision in ("approve", "deny"):
                        session.record_decision(payload["confirmation_token"], decision)
                    elif decision == "live" and task_id in self._present:  # not dropped meanwhile
                        self._cards[task_id] = {**copy.deepcopy(payload), "session_id": session.session_id,
                                                "expires_at_epoch_ms": time.time() * 1000 + payload["ttl_seconds"] * 1000}
                    else:
                        session.withdraw_confirmation(payload["confirmation_token"])  # nobody is there
                elif kind == "tool_running":
                    ran.append(step["id"])
                    locks.close()  # the handler takes its own locks on the tool executor
        finally:
            self._cards.pop(task_id, None)
            locks.close()
            session.decision_guard = None
            session.write_guard = None
            session.run_step_call = None
            session._turn_in_flight = False
            if results:
                eventlog.message(session, {"role": "user", "content": [results[-1]]})
            _tasks().release_claim(path, step["id"], session.session_id)
            if ran and _tasks()._effectful(step["tool"]):
                # The freshness chain's next link: only a runner change moves it, and only from
                # the chain's last link; a read never does, so a change seen after one, or before
                # an uncarded step, is someone else's (drift, issue 03).
                if not covered:
                    run_envelope.settle(path, tool_use_id, ctx, before[0] if before else None)
                else:  # issue 22: only this call's own receipt
                    run_envelope.settle_own(path, tool_use_id, ctx, before[0] if before else None, receipts)
            if refused == ["envelope"]:
                self._envelope_refused(path, step)
            elif refused:
                _update(path, lambda t: _stop_in(t, "needs_user", "locked" if refused == ["busy"] else "recheck"))
            elif decision == "envelope" and carded:
                self._envelope_refused(path, step)
            elif covered and run_envelope.PICKUP_KIND in errors:
                self._envelope_refused(path, step)  # refused at pickup, before any write (issue 22)
            elif decision == "envelope" and errors and not ran:
                # Refused before the gate (the plan's own admission): never retried unattended.
                if "task_brief_stale" in errors:
                    from services import run_envelope
                    run_envelope.refused_before_gate(path, tool_use_id, step["tool"], "brief_stale")
                    _update(path, lambda t: _stop_in(t, "paused", "envelope_brief_stale")
                            if t["run"]["status"] in _DRIVEN else False)
                else:
                    self._wait_for_user(path, "card", step["id"], envelope_refused=True)
            elif errors and not ran and "task_brief_stale" in errors:
                # Any other step the plan refused on a stale brief: dispatching it again on each
                # tick changes nothing, so the run stops for the user's new brief (issue 08).
                _update(path, lambda t: _stop_in(t, "needs_user", "brief_stale")
                        if t["run"]["status"] in _DRIVEN else False)
            self.wake(path)

    def _envelope_refused(self, path, step):
        """The envelope did not admit the step (issue 03): an ended envelope
        or a broken freshness chain pauses the run and notifies; any other
        refusal waits for the user's card on that step."""
        from harness import run_ic
        from services import run_envelope
        reason = run_envelope.last_refusal(path)
        if reason == run_envelope.IC_BUDGET_KIND and run_ic.budget_gap(path, step["id"]):
            return  # study harness 36 (A2): the case did not run; the report lists its chapter's gap
        if reason in run_envelope.PAUSING:
            if reason in ("expired", "exhausted"):
                run_envelope.end(path, reason, reason)
            _update(path, lambda t: _stop_in(t, "paused", "envelope_" + reason) if t["run"]["status"] in _DRIVEN else False)
        else:
            self._wait_for_user(path, "card", step["id"], envelope_refused=True)

    # restart

    def _recover(self, path, ctx=None):
        """A run taken over from a lapsed lease (design §6.6 restart): settle
        waiting queue steps from their rows, follow live ones again, lost
        ones are uncertain (SC-09: nothing is requeued); any uncertain step
        is `needs_user`; 3 restarts in an hour pause the run."""
        from harness import continuation
        tasks = _tasks()
        task = _read(path)
        for step in task["steps"]:
            if step["status"] != "waiting":
                continue
            ticket = (task["task_id"], step["id"], step.get("attempt_id"))
            if step["job"].get("kind") != "queue":
                continue  # a foreground job: `_reconcile_lost` below decides
            states = [continuation._queue_job_status(job) for job in step["job"]["jobs"]]
            if states and all(s in ("queued", "running") for s in states):
                continuation.follow_queue_job(path, ticket)
            elif states and (all(s not in ("queued", "running", "unknown") for s in states)
                             or all(j.get("kind") in continuation.STUDY_STAGE_KINDS.values() for j in step["job"]["jobs"])):
                # LC-45 (L7): a run that was in flight at the restart has no live record (the disk holds
                # only an earlier run's, which the step's attempt rejects): it reads `unknown` and
                # settles uncertain, never left waiting.
                continuation.settle_queue_from_record(path, ticket)
        if ctx is not None:
            from harness import run_eh, run_loops
            run_loops.recover_engines(path, ctx, instance=self.instance, now=self.clock())
            run_eh.recover(path, ctx, instance=self.instance, now=self.clock())  # issue 07 B3a
            from harness import run_ic
            run_ic.recover(path, ctx, instance=self.instance, now=self.clock())  # study harness 14
        with tasks._LOCK:
            task = _read(path)
            tasks._reconcile_lost(path, task)
        from harness import send_reservation
        lost_sends = send_reservation.reconcile(path, boot=self.instance, now=self.clock())
        task = _read(path)
        runner = task["run"].get("runner") or {}
        now = self.clock()
        if len([t for t in runner.get("restart_times", []) if now - t < RESTART_WINDOW_SECONDS]) >= MAX_RESTARTS:
            raise _Stop("paused", "restarts")
        if lost_sends or any(s["status"] == "uncertain" for s in task["steps"]):
            raise _Stop("needs_user", "uncertain")


_DEFAULT = None


def enabled():
    """On in the app; off under pytest unless a test starts its own Runner."""
    default = "0" if "PYTEST_CURRENT_TEST" in os.environ else "1"
    return os.environ.get("PYPSA_GUI_HARNESS_RUNNER", default) == "1"


def start_default():
    global _DEFAULT
    if _DEFAULT is None and enabled():
        _DEFAULT = Runner()
        _DEFAULT.start()
    return _DEFAULT


def stop_default():
    global _DEFAULT
    if _DEFAULT is not None:
        _DEFAULT.stop()
        _DEFAULT = None


def present(task_id):
    """The user opened the run (issue 08 wires the companion to this)."""
    if _DEFAULT is not None:
        _DEFAULT.present(task_id)


def live_card(task_id):
    """The card the run waits on while the user is there, or None."""
    return _DEFAULT.live_card(task_id) if _DEFAULT is not None else None


def drop_card(task_id):
    """Pause and stop drop the run's live card (issue 08, GK B (3))."""
    if _DEFAULT is not None:
        _DEFAULT.drop_card(task_id)
