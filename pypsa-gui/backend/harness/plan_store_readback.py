# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""A3.6 (AA 43, slice f): the plan stores of the assistant (task checkpoints,
experiment plans and ledgers, the campaign record) are read back from the
stores themselves, never from the tool's return.

Three stores, one read each, taken under the store's own lock with a bounded
wait (``campus_file_readback._held``; a lock that stays busy reads uncertain):

- ``<project>/assistant_tasks/<task_id>.json`` (``services.assistant_tasks``),
  the id being the owner-scoped one the store derives from the request id;
- ``<project>/experiments/<id>.json`` (the plan), ``experiments/index.json``
  (request id to plan) and ``<project>/experiment_execution/<id>.json`` (the
  ledger of an armed plan; a two-case plan keeps both receipts in it);
- the reliability campaign in the active context's ``solver_state``.

The expected value comes from the arguments and the acting user and project,
taken before the call (a project is found with ``project_registry.find_project``
on the project the task or experiment code itself binds), and is bound to the
REQUEST: the id the model named, or the id the store derives from the request
id, in this project and for this owner. A file under that name that carries
another id, project or owner is not it.

- ``start_task``: the file exists, is this task (id, project, owner), carries the
  stripped title and, for a plain plan, exactly the requested steps (id, tool,
  args; later step states do not matter, a repeated request returns the stored
  plan and counts as stored). A brief reads present or absent as requested; a
  run reads the requested profile and mode.
- ``cancel_task``: the task reads ``cancelled`` (and its run too). A task
  already ``completed`` is not cancelled by the call: ``failed`` with
  ``nothing_to_cancel``. A task already ``cancelled`` before the call is a no-op:
  ``failed`` with ``already_cancelled`` (never completed).
- ``resolve_task_step``: the step that was next (the first not completed, not
  superseded, not judged) reads ``completed`` (``outcome=completed``) or
  ``pending`` with one more retry and no result (``outcome=retry``); a step that
  was not failed, uncertain or cancelled before is ``failed`` with
  ``nothing_to_resolve``. A run that moved the step on meanwhile reads uncertain.
- ``start_experiment``: the plan file is this experiment (the id derives from
  the request id) with the requested title, domain, baseline run, case ids,
  labels and typed changes, and the index maps the request to it and lists it
  (only the request's own index entry is judged: another request's entry
  moving changes no verdict); a plan with no index entry is ``partial``.
- ``prepare_experiment``: the plan carries a validated preflight of its own
  plan digest, one case check per case, stamped later than the one before
  the call; an identical stamp means the call stored nothing.
- ``advance_experiment``: the plan reserves the ledger (one operation naming the
  preflight digest) and the ledger file is this plan's (ids, plan digest,
  preflight digest, finite start); a plan reserving a ledger that is missing is
  ``partial``. An already armed plan only reads its ledger again, which counts as
  stored.
- ``cancel_experiment``: the ledger reads ``cancelled`` (and each receipt of a
  two-case ledger); a plan with no ledger is ``failed`` with
  ``nothing_to_cancel``, one already cancelled before the call ``failed`` with
  ``already_cancelled``.
- ``start_campaign``: the context holds a campaign with the stripped objective,
  the budget (default 30), no spend and no study log, and not the one that was
  there before.
- ``end_campaign``: the campaign that was there is gone; none before is
  ``failed`` with ``already_ended``.

The campaign tools carry ``check: process_local``: the campaign lives in process
memory, so a campaign missing after a start reads uncertain, and a campaign gone
after an end cannot be told from a restart.

Only the request's own files are read: a plan, ledger, index or task of another
id, whatever it holds, is never opened. A file that is a directory, unreadable,
not JSON, deeply nested, or holds a non-finite number reads uncertain
(``readback_failed``), never absent: only a missing file is absent.

Left unverified, and why:

- ``resume_task``: its effect depends on a chat's in-flight turn and, for a run,
  on a continuation the runner takes; no end state in the checkpoint follows from
  the request.
- ``refresh_experiment``: it saves what the live job and run evidence read now;
  the stored ledger is a re-derivation of those, so reading it back would re-run
  the tool's own observation.
- ``reconcile_experiment``: its outcome is chosen by the submission proof chain
  (``experiment_reconciliation._recover``), the tool's own computation.

Limits: the limits of an experiment plan and the normalised brief of a task are
not compared (the stores normalise them); the steps of a task are compared only
for the plain plan (a run's harness adds its own); other steps of a resolved task
are not judged; a ledger's job and case fields are not compared (a later refresh
moves them). The read does not tell who else changed a file between the call and
the read: a changed file that still matches the request reads completed. The
`unit` of a change is not compared (the store keeps and digests it; a replay is
protected because the store refuses a different digest). One shared experiment
`index.json` that cannot be read makes every start_experiment verdict of that
project uncertain. A replay through the store's old project-wide request_id key
reads completed when that key names the request's own plan and uncertain when it
names another record.
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import time
import uuid
from datetime import datetime
from pathlib import Path

from harness.campus_file_readback import _held
from harness.upload_export_readback import _Refused

logger = logging.getLogger(__name__)

START_TASK = "start_task"
CANCEL_TASK = "cancel_task"
RESOLVE = "resolve_task_step"
START_EXP = "start_experiment"
PREPARE = "prepare_experiment"
ADVANCE = "advance_experiment"
CANCEL_EXP = "cancel_experiment"
START_CAMP = "start_campaign"
END_CAMP = "end_campaign"
TOOLS = frozenset(
    {
        START_TASK,
        CANCEL_TASK,
        RESOLVE,
        START_EXP,
        PREPARE,
        ADVANCE,
        CANCEL_EXP,
        START_CAMP,
        END_CAMP,
    }
)
_LOCAL = frozenset({START_CAMP, END_CAMP})
_TASKS = frozenset({START_TASK, CANCEL_TASK, RESOLVE})
_CAMPAIGNS = _LOCAL
_ABSENT = "absent"
_BAD = "bad"
_OK = "ok"
_RESOLVABLE = ("uncertain", "failed", "cancelled")
_LEDGER_STATES = frozenset(
    {
        "ready",
        "submitting",
        "submitted",
        "running",
        "completed",
        "failed",
        "uncertain",
        "unavailable",
        "budget_stopped",
    }
)


# ── reading a file ───────────────────────────────────────────────────────────


def _nonfinite(_constant):
    raise ValueError("non-finite number")


def _load(path: Path):
    """``(absent,)``, ``(bad,)`` or ``(ok, data)``: only a missing file is absent."""
    try:
        if path.is_symlink():
            return (_BAD,)
        raw = path.read_bytes()
    except FileNotFoundError:
        return (_ABSENT,)
    except OSError:  # a directory, a permission, a dead link
        return (_BAD,)
    try:
        data = json.loads(raw, parse_constant=_nonfinite)
    except (ValueError, RecursionError):  # not JSON, NaN, too deeply nested
        return (_BAD,)
    return (_OK, data) if isinstance(data, dict) else (_BAD,)


def _sha(value) -> str | None:
    try:
        blob = json.dumps(value, sort_keys=True, allow_nan=False).encode()
    except (TypeError, ValueError, RecursionError):
        return None
    return hashlib.sha256(blob).hexdigest()


def _finite(value) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
    )


def _eq(a, b) -> bool:
    """Equal, and the same JSON type (``True`` is not ``1``)."""
    if isinstance(a, bool) or isinstance(b, bool):
        return a is b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return a == b
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(_eq(a[k], b[k]) for k in a)
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(_eq(x, y) for x, y in zip(a, b))
    return type(a) is type(b) and a == b


# ── where, and what is asked ─────────────────────────────────────────────────


def _context(tool: str):
    from services import assistant_tasks
    from services.pypsa_service import PyPSAService

    if tool in _TASKS:
        return assistant_tasks.RUN_CONTEXT.get() or PyPSAService.get_active_context()
    return PyPSAService.get_active_context()


def _where(tool: str) -> dict:
    """Project folder, project id and acting user, as the store binds them."""
    from services import chat_tools, project_registry

    ctx = _context(tool)
    if not ctx.loaded_project or not ctx.project_uuid:
        raise _Refused
    with chat_tools._acting() as (db, user):
        project = project_registry.find_project(db, user, str(ctx.project_uuid))
        if project is None:
            raise _Refused
        return {
            "root": str(project_registry.project_dir(project)),
            "project": str(project.id),
            "owner": str(user.id),
        }


def _uuid_arg(value) -> str:
    try:
        text = str(uuid.UUID(value))
    except (ValueError, TypeError, AttributeError) as exc:
        raise _Refused from exc  # the store answers not found for a malformed id
    if text != value:
        raise _Refused
    return text


def _text(value, low: int, high: int) -> str:
    if not isinstance(value, str) or not low <= len(value.strip()) <= high:
        raise _Refused
    return value.strip()


def _task_want(tool: str, args: dict, where: dict) -> dict:
    if tool != START_TASK:
        return {"id": _uuid_arg(args.get("task_id"))}
    request_id = args.get("request_id")
    if not isinstance(request_id, str) or not 1 <= len(request_id) <= 64:
        raise _Refused
    run = args.get("run")
    if run is not None and not isinstance(run, dict):
        raise _Refused
    steps = args.get("steps")
    want = {
        "id": str(
            uuid.uuid5(
                uuid.NAMESPACE_URL, f"{where['project']}:{where['owner']}:{request_id}"
            )
        ),
        "title": _text(args.get("title"), 1, 120),
        "brief": args.get("brief") is not None,
        "run": None if run is None else {k: run.get(k) for k in ("profile", "mode")},
    }
    if run is None:
        try:
            want["steps"] = [{k: s[k] for k in ("id", "tool", "args")} for s in steps]
            json.dumps(want["steps"], allow_nan=False)
        except (KeyError, TypeError, ValueError) as exc:
            raise _Refused from exc
    return want


def _resolve_want(args: dict) -> dict:
    outcome = args.get("outcome")
    if outcome not in ("completed", "retry"):
        raise _Refused
    return {"id": _uuid_arg(args.get("task_id")), "outcome": outcome}


def _case_list(cases) -> list:
    """The requested cases, reduced to what the plan keeps of them."""
    out = []
    for raw in cases:
        if not isinstance(raw, dict) or not isinstance(raw.get("changes"), list):
            raise _Refused
        case = {"id": raw.get("id"), "changes": []}
        if raw.get("label") is not None:
            case["label"] = raw["label"]
        for change in raw["changes"]:
            if not isinstance(change, dict):
                raise _Refused
            case["changes"].append(
                {k: change.get(k) for k in ("path", "value_type", "value")}
            )
        out.append(case)
    return out


def _experiment_want(tool: str, args: dict, where: dict) -> dict:
    if tool != START_EXP:
        return {"id": _uuid_arg(args.get("experiment_id"))}
    request_id = args.get("request_id")
    if (
        not isinstance(request_id, str)
        or not request_id.strip()
        or not 1 <= len(request_id) <= 64
    ):
        raise _Refused
    base = f"{where['project']}:{where['owner']}:{request_id}"
    baseline = args.get("baseline_run_id")
    if baseline is not None and not isinstance(baseline, str):
        raise _Refused
    domain = args.get("domain", "network")
    if not isinstance(domain, str):
        raise _Refused
    return {
        "id": str(uuid.uuid5(uuid.NAMESPACE_URL, base)),
        "key": hashlib.sha256(base.encode()).hexdigest(),
        "request_id": request_id,
        "title": _text(args.get("title"), 1, 120),
        "domain": domain,
        "baseline": baseline,
        "cases": _case_list(args.get("cases")),
    }


def _campaign_want(tool: str, args: dict) -> dict:
    from services.adequacy import campaign

    if tool == END_CAMP:
        return {}
    objective = args.get("objective")
    if not isinstance(objective, str):
        raise _Refused
    objective = objective.strip()
    if not objective or len(objective) > campaign.MAX_OBJECTIVE_LEN:
        raise _Refused
    budget = args.get("budget_solves")
    try:
        budget = campaign.DEFAULT_BUDGET_SOLVES if budget is None else int(budget)
    except (TypeError, ValueError, OverflowError) as exc:
        raise _Refused from exc
    if not 1 <= budget <= campaign.MAX_BUDGET_SOLVES:
        raise _Refused
    return {"objective": objective, "budget": budget}


# ── the stores ───────────────────────────────────────────────────────────────


def _paths(tool: str, where: dict, want: dict) -> dict:
    root = Path(where["root"])
    if tool in _TASKS:
        return {"task": root / "assistant_tasks" / (want["id"] + ".json")}
    names = {"record": root / "experiments" / (want["id"] + ".json")}
    if tool == START_EXP:
        names["index"] = root / "experiments" / "index.json"
    elif tool in (ADVANCE, CANCEL_EXP):
        names["ledger"] = root / "experiment_execution" / (want["id"] + ".json")
    return names


def _locks(tool: str) -> list:
    from services import assistant_tasks
    from services import experiments

    return [assistant_tasks._LOCK if tool in _TASKS else experiments._LOCK]


def _files(tool: str, where: dict, want: dict) -> dict:
    out = {}
    with _held(_locks(tool)):
        for role, path in _paths(tool, where, want).items():
            out[role] = _load(path)
            if role == "index":
                out[role] = _own_entry(out[role], want)
    return out


def _own_entry(found: tuple, want: dict) -> tuple:
    """The index reduced to the request's own entry: another request's entry
    moving does not change what this call is judged on."""
    if found == (_ABSENT,):  # no index holds no entry: the same as an index without it
        return (_OK, {"entry": None, "legacy": False, "listed": False})
    if found[0] != _OK:
        return found
    by_request, order = found[1].get("by_request"), found[1].get("order")
    if not isinstance(by_request, dict) or not isinstance(order, list):
        return (_BAD,)
    # the store's own lookup (services/experiments.py): the hashed key, else the
    # old project-wide raw request_id, which it still honours on purpose
    entry = by_request.get(want["key"])
    legacy = not entry and by_request.get(want["request_id"])
    return (
        _OK,
        {
            "entry": entry or legacy or None,
            "legacy": bool(legacy),
            "listed": want["id"] in order,
        },
    )


def _campaign() -> tuple:
    """``(absent,)`` or ``(ok, facts)`` of the active context's campaign, and
    the project the context is (a campaign belongs to its context)."""
    from services.adequacy import campaign
    from services.pypsa_service import PyPSAService

    ctx = PyPSAService.get_active_context()
    with _held([ctx.solver_state_lock]):
        found = campaign._get(ctx)
        if found is None:
            return str(ctx.project_uuid), (_ABSENT,)
        return str(ctx.project_uuid), (
            _OK,
            {
                "objective": found.objective,
                "budget": found.budget_solves,
                "started": found.started_at,
                "spent": found.spent_solves,
                "entries": len(found.entries),
            },
        )


def _state(tool: str, where: dict | None, want: dict) -> dict:
    if tool in _CAMPAIGNS:
        project, found = _campaign()
        return {"project": project, "campaign": found}
    return _files(tool, where, want)


# ── note / read ──────────────────────────────────────────────────────────────


def _request(tool: str, args: dict, where: dict | None) -> dict:
    if tool in _CAMPAIGNS:
        return _campaign_want(tool, args)
    if tool == RESOLVE:
        return _resolve_want(args)
    if tool in _TASKS:
        return _task_want(tool, args, where)
    return _experiment_want(tool, args, where)


def note(tool: str, args: dict) -> dict:
    """The request, who acts and where, and the stores before the call."""
    try:
        args = dict(args or {})
        out = {"tool": tool, "at": time.time()}
        try:
            where = None if tool in _CAMPAIGNS else _where(tool)
            want = _request(tool, args, where)
        except _Refused:
            return {**out, "refused": True}
        out.update(where=where, want=want, state=_state(tool, where, want))
        return out
    except Exception:  # noqa: BLE001 - no note reads uncertain later
        logger.warning("plan store read-back: no note for %s", tool, exc_info=True)
        return {"tool": tool, "error": True}


def read(note_: dict | None) -> dict:
    if not note_ or note_.get("error"):
        return {"error": "no_note"}
    if note_.get("refused"):
        return {"state": None}
    try:
        return {"state": _state(note_["tool"], note_["where"], note_["want"])}
    except Exception:  # noqa: BLE001 - an unreadable store is not evidence
        logger.warning("plan store read-back failed", exc_info=True)
        return {"error": "readback_failed"}


# ── classify ─────────────────────────────────────────────────────────────────


def _miss(changed: bool) -> dict:
    return {
        "outcome": "uncertain" if changed else "failed",
        "reason": "not_as_requested",
    }


def _cannot() -> dict:
    return {"outcome": "uncertain", "reason": "readback_failed"}


def _files_of(state: dict) -> dict:
    """The role -> file read of a state (a campaign state has one role)."""
    if "campaign" in state:
        return {"campaign": state["campaign"]}
    return state


def _blind(*states) -> bool:
    return any(
        part == (_BAD,) for state in states for part in _files_of(state).values()
    )


def _changed(was: dict, now: dict) -> bool:
    return was != now


def _task_ok(task: dict, note_: dict) -> bool:
    where, want = note_["where"], note_["want"]
    return (
        task.get("task_id") == want["id"]
        and task.get("project_id") == where["project"]
        and task.get("owner_id") == where["owner"]
        and isinstance(task.get("steps"), list)
        and all(isinstance(s, dict) for s in task["steps"])
    )


def _next_step(task: dict):
    return next(
        (
            s
            for s in task["steps"]
            if s.get("status") != "completed"
            and not s.get("superseded")
            and not s.get("judged_by")
        ),
        None,
    )


def _start_task(note_, now, changed) -> dict:
    want, found = note_["want"], now["task"]
    if found == (_ABSENT,):
        return _miss(changed)
    task = found[1]
    if not _task_ok(task, note_) or task.get("title") != want["title"]:
        return _miss(changed)
    if (task.get("brief") is not None) != want["brief"]:
        return {"outcome": "partial", "reason": "not_as_requested"}
    if want["run"] is not None:
        run = task.get("run")
        got = (
            {k: run.get(k) for k in ("profile", "mode")}
            if isinstance(run, dict)
            else None
        )
        if got != want["run"]:
            return {"outcome": "partial", "reason": "not_as_requested"}
    else:
        got = [{k: s.get(k) for k in ("id", "tool", "args")} for s in task["steps"]]
        if not _eq(got, want["steps"]) or task.get("run"):
            return {"outcome": "partial", "reason": "not_as_requested"}
    return {"outcome": "completed", "reason": None}


def _cancel_task(note_, now, changed) -> dict:
    was, found = note_["state"]["task"], now["task"]
    if found == (_ABSENT,):
        if was == (_ABSENT,):
            return {"outcome": "failed", "reason": "nothing_to_cancel"}
        return _miss(changed)
    task = found[1]
    if not _task_ok(task, note_):
        return _miss(changed)
    before = was[1] if was[0] == _OK and _task_ok(was[1], note_) else None
    if before is not None and before.get("status") == "completed":
        if task.get("status") == "completed":
            return {"outcome": "failed", "reason": "nothing_to_cancel"}
        return {"outcome": "uncertain", "reason": "not_as_requested"}
    if task.get("status") != "cancelled":
        return _miss(changed)
    run = task.get("run")
    if isinstance(run, dict) and run.get("status") != "cancelled":
        return {"outcome": "partial", "reason": "not_as_requested"}
    if before is None:  # nothing before to compare: the end state is the request
        return {"outcome": "completed", "reason": None}
    if before.get("status") == "cancelled":  # cancelled already: a no-op
        if changed:
            return {"outcome": "uncertain", "reason": "not_as_requested"}
        return {"outcome": "failed", "reason": "already_cancelled"}
    for step in task["steps"]:
        job = step.get("job")
        if isinstance(job, dict) and job.get("continuation") in ("armed", "due"):
            return {"outcome": "partial", "reason": "not_as_requested"}
    return {"outcome": "completed", "reason": None}


def _resolve(note_, now, changed) -> dict:
    want, was, found = note_["want"], note_["state"]["task"], now["task"]
    if was[0] != _OK or found[0] != _OK:
        return _miss(changed) if found == (_ABSENT,) else _cannot()
    before, task = was[1], found[1]
    if not _task_ok(before, note_) or not _task_ok(task, note_):
        return _miss(changed)
    step = _next_step(before)
    if step is None or step.get("status") not in _RESOLVABLE:
        return {"outcome": "failed", "reason": "nothing_to_resolve"}
    if before.get("status") in ("completed", "cancelled"):
        return {"outcome": "failed", "reason": "nothing_to_resolve"}
    then = next((s for s in task["steps"] if s.get("id") == step.get("id")), None)
    if (
        then is None
        or then.get("tool") != step.get("tool")
        or not _eq(then.get("args"), step.get("args"))
    ):
        return _miss(changed)
    if want["outcome"] == "completed":
        if then.get("status") != "completed" or "result" not in then:
            return _miss(changed)
        return {"outcome": "completed", "reason": None}
    retries = step.get("retries", 0) + 1
    if then.get("retries") != retries:
        return _miss(changed)
    if then.get("status") == "pending" and "result" not in then:
        return {"outcome": "completed", "reason": None}
    # a run goes on by itself once the step is pending: the retry was counted
    # (the store changed), so a step that moved on reads uncertain
    return _miss(changed)


def _index_of(note_, now) -> bool:
    """Whether the index maps the request to the plan and lists it."""
    found = now["index"]
    return found[1]["entry"] == note_["want"]["id"] and found[1]["listed"]


def _record_ok(record: dict, note_) -> bool:
    where, want = note_["where"], note_["want"]
    return (
        record.get("experiment_id") == want["id"]
        and record.get("project_id") == where["project"]
        and record.get("owner_id") == where["owner"]
        and isinstance(record.get("cases"), list)
    )


def _plan_matches(record: dict, want: dict) -> bool:
    cases = record["cases"]
    if len(cases) != len(want["cases"]):
        return False
    for kept, asked in zip(cases, want["cases"]):
        if not isinstance(kept, dict) or kept.get("id") != asked["id"]:
            return False
        if kept.get("label") != asked.get("label"):
            return False
        changes = kept.get("changes")
        if not isinstance(changes, list) or len(changes) != len(asked["changes"]):
            return False
        for got, req in zip(changes, asked["changes"]):
            if not isinstance(got, dict) or not all(
                _eq(got.get(k), req[k]) for k in ("path", "value_type", "value")
            ):
                return False
    return (
        record.get("title") == want["title"]
        and record.get("domain") == want["domain"]
        and record.get("baseline_run_id") == want["baseline"]
        and record.get("request_id") == want["request_id"]
    )


def _start_experiment(note_, now, changed) -> dict:
    found = now["record"]
    idx = now["index"][1] if now["index"][0] == _OK else {}
    if idx.get("legacy") and idx["entry"] != note_["want"]["id"]:
        # the store replayed a record through its old project-wide key that
        # this read does not open: it cannot be judged here
        return _cannot()
    if found == (_ABSENT,):
        return _miss(changed)
    record = found[1]
    if not _record_ok(record, note_) or not _plan_matches(record, note_["want"]):
        return _miss(changed)
    if not _index_of(
        note_, now
    ):  # the plan was written, the request never indexed to it
        return {"outcome": "partial", "reason": "not_as_requested"}
    return {"outcome": "completed", "reason": None}


def _stamp(value) -> datetime | None:
    try:
        return datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None


def _prepare(note_, now, changed) -> dict:
    was, found = note_["state"]["record"], now["record"]
    if found == (_ABSENT,):
        return _miss(changed)
    record = found[1]
    if not _record_ok(record, note_):
        return _miss(changed)
    preflight = record.get("preflight")
    if not isinstance(preflight, dict):
        return _miss(changed)
    plan = preflight.get("plan_sha256")
    checks = preflight.get("case_checks")
    ids = [c.get("id") for c in record["cases"] if isinstance(c, dict)]
    if (
        preflight.get("status") != "validated"
        or preflight.get("project_id") != note_["where"]["project"]
        or not isinstance(plan, str)
        or plan != record.get("plan_sha256")
        or [c.get("case_id") for c in checks if isinstance(c, dict)] != ids
        or len(checks) != len(ids)
        or record.get("operations")
    ):
        return {"outcome": "partial", "reason": "not_as_requested"}
    stamp = _stamp(preflight.get("prepared_at"))
    if stamp is None:
        return _cannot()
    if was[0] == _OK and isinstance(was[1].get("preflight"), dict):
        old = _stamp(was[1]["preflight"].get("prepared_at"))
        if old is not None and stamp == old:  # stored by an earlier call
            return {"outcome": "failed", "reason": "not_as_requested"}
    return {"outcome": "completed", "reason": None}


def _ledger_linked(ledger: dict, record: dict, note_) -> bool:
    where = note_["where"]
    return (
        ledger.get("experiment_id") == note_["want"]["id"]
        and ledger.get("project_id") == where["project"]
        and ledger.get("owner_id") == where["owner"]
        and ledger.get("plan_sha256") == record.get("plan_sha256")
        and isinstance(ledger.get("plan_sha256"), str)
        and ledger.get("preflight_sha256") == _sha(record.get("preflight"))
    )


def _reserved(record: dict) -> bool:
    ops = record.get("operations")
    return (
        isinstance(ops, list)
        and len(ops) == 1
        and isinstance(ops[0], dict)
        and ops[0].get("preflight_sha256") == _sha(record.get("preflight"))
    )


def _advance(note_, now, changed) -> dict:
    found, led = now["record"], now["ledger"]
    if found == (_ABSENT,):
        return _miss(changed)
    record = found[1]
    if not _record_ok(record, note_) or len(record["cases"]) not in (1, 2):
        return _miss(changed)
    if not _reserved(record):
        return _miss(changed)
    if led == (_ABSENT,):  # reserved, and no ledger behind the reservation
        return {"outcome": "partial", "reason": "not_as_requested"}
    ledger = led[1]
    if not _ledger_linked(ledger, record, note_):
        return _miss(changed)
    if not _finite(ledger.get("started_at")):
        return _cannot()
    if len(record["cases"]) == 1:
        shaped = ledger.get("status") in _LEDGER_STATES
    else:
        cases = ledger.get("cases")
        shaped = isinstance(cases, dict) and set(cases) == {
            c.get("id") for c in record["cases"]
        }
    if not shaped:
        return {"outcome": "partial", "reason": "not_as_requested"}
    return {"outcome": "completed", "reason": None}


def _cancel_experiment(note_, now, changed) -> dict:
    was, found, led = note_["state"]["ledger"], now["record"], now["ledger"]
    if found == (_ABSENT,):
        return _miss(changed)
    record = found[1]
    if not _record_ok(record, note_):
        return _miss(changed)
    if led == (_ABSENT,):
        if was == (_ABSENT,):
            return {"outcome": "failed", "reason": "nothing_to_cancel"}
        return _miss(changed)
    ledger = led[1]
    if not _ledger_linked(ledger, record, note_):
        return _miss(changed)
    if ledger.get("cancelled") is not True:
        return _miss(changed)
    if was[0] == _OK and was[1].get("cancelled") is True:  # a no-op
        if changed:
            return {"outcome": "uncertain", "reason": "not_as_requested"}
        return {"outcome": "failed", "reason": "already_cancelled"}
    receipts = ledger.get("cases")
    if isinstance(receipts, dict) and any(
        not isinstance(r, dict) or r.get("cancelled") is not True
        for r in receipts.values()
    ):
        return {"outcome": "partial", "reason": "not_as_requested"}
    return {"outcome": "completed", "reason": None}


def _same_campaign(a: tuple, b: tuple) -> bool:
    return a[0] == b[0] == _OK and a[1]["started"] == b[1]["started"]


def _start_campaign(note_, now, changed) -> dict:
    was, found = note_["state"]["campaign"], now["campaign"]
    if now["project"] != note_["state"]["project"]:
        return _cannot()  # another project's context: not the one the call used
    if found == (_ABSENT,):
        return _cannot()
    facts, want = found[1], note_["want"]
    if _same_campaign(was, found):  # the campaign already there: no new one
        return _miss(changed)
    if (
        facts["objective"] != want["objective"]
        or facts["budget"] != want["budget"]
        or facts["spent"] != 0
        or facts["entries"] != 0
    ):
        return {"outcome": "partial", "reason": "not_as_requested"}
    return {"outcome": "completed", "reason": None}


def _end_campaign(note_, now, changed) -> dict:
    was, found = note_["state"]["campaign"], now["campaign"]
    if now["project"] != note_["state"]["project"]:
        return _cannot()
    if was == (_ABSENT,):
        if found == (_ABSENT,):
            return {"outcome": "failed", "reason": "already_ended"}
        return {"outcome": "uncertain", "reason": "not_as_requested"}
    if found == (_ABSENT,):
        return {"outcome": "completed", "reason": None}
    if _same_campaign(was, found):
        return _miss(changed)
    return {"outcome": "uncertain", "reason": "not_as_requested"}


_VERDICTS = {
    START_TASK: _start_task,
    CANCEL_TASK: _cancel_task,
    RESOLVE: _resolve,
    START_EXP: _start_experiment,
    PREPARE: _prepare,
    ADVANCE: _advance,
    CANCEL_EXP: _cancel_experiment,
    START_CAMP: _start_campaign,
    END_CAMP: _end_campaign,
}


def classify(note_: dict | None, read_: dict | None) -> dict:
    """Pure: the outcome of one call from its note and an independent read.
    Never raises. The two campaign tools carry ``check: process_local``."""
    try:
        verdict = _classify(note_, read_)
    except Exception:  # noqa: BLE001 - an outcome is always returned
        logger.warning("plan store read-back: classify failed", exc_info=True)
        verdict = _cannot()
    if isinstance(note_, dict) and note_.get("tool") in _LOCAL:
        verdict = {**verdict, "check": "process_local"}
    return verdict


def _classify(note_: dict | None, read_: dict | None) -> dict:
    if not note_ or note_.get("error"):
        return {"outcome": "uncertain", "reason": "no_submission"}
    if not isinstance(read_, dict) or "error" in read_:
        return _cannot()
    if note_.get("refused"):  # the store would have refused the request
        return {"outcome": "failed", "reason": "not_as_requested"}
    now = read_["state"]
    if _blind(note_["state"], now):
        return _cannot()
    return _VERDICTS[note_["tool"]](note_, now, _changed(note_["state"], now))


def project(note_: dict | None) -> dict:
    return classify(note_, read(note_))


def project_raised(note_: dict | None) -> dict:
    """A call whose handler raised: failed only when nothing it could write
    changed."""
    read_ = read(note_)
    verdict = classify(note_, read_)
    if (
        note_
        and not note_.get("error")
        and not note_.get("refused")
        and "error" not in read_
        and not _blind(note_["state"], read_["state"])
    ):
        if not _changed(note_["state"], read_["state"]):
            out = {"outcome": "failed", "reason": None}
        else:
            out = {"outcome": "uncertain", "reason": "changed_before_error"}
    elif note_ and note_.get("refused"):
        out = {"outcome": "failed", "reason": None}
    else:
        out = verdict
    if note_ and note_.get("tool") in _LOCAL:
        out = {**out, "check": "process_local"}
    return out
