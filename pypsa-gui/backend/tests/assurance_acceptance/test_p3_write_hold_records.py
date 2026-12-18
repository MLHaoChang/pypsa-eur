# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT

"""A timed-out write is held for every chat on its project (assistant-assurance
issue 46).

Issue 11 S3 held a timed-out write in its own chat only. On a saved project
the hold is now also an `assistant_job_holds` record, so:
- while it is open, another chat's call of that tool on the project is denied
  (`operation_pending` with the same args, `operation_conflict` with other
  ones), and a failed read of the records denies too (N4);
- it ends for every chat when the worker's done-callback runs (success,
  exception, cancel), and time alone never clears it;
- a record whose owner process is gone (a restart) clears once its lease
  lapses, by the in-process rule, so it never blocks forever.
"""

# ruff: noqa: F811 - pytest fixtures imported from the sibling suites

from __future__ import annotations

import concurrent.futures
import time
import uuid

import pytest

from harness import job_hold_store, job_holds
from harness.session import ChatSession
from tests.assurance_acceptance.test_p3_job_hold_records import project  # noqa: F401
from tests.assurance_acceptance.test_p3_write_holds import (  # noqa: F401
    ARGS,
    OTHER,
    UNVERIFIED,
    _call,
    _error,
    _land,
    _result,
    _time_out,
    slow,
)


def _rows(project_id, tool=UNVERIFIED):
    return job_hold_store.active(project_id, tool)


def _open(session=None, fingerprint="F"):
    future = concurrent.futures.Future()
    hold = job_holds.open_on_write_timeout(
        session or ChatSession(), UNVERIFIED, fingerprint, "tu", future, None
    )
    return hold, future


def _check(session, fingerprint="F"):
    return job_holds.check(session, UNVERIFIED, ARGS, fingerprint)


def _foreign_row(project_id, lease_until, owner="replica-before-restart"):
    record_id = uuid.uuid4().hex
    job_hold_store.write(
        record_id=record_id,
        project_id=project_id,
        tool=UNVERIFIED,
        fingerprint="F",
        job_id=None,
        opened="tool_timeout",
        opened_at=time.time() - 120,
        opened_by=None,
        owner_replica_id=owner,
        lease_until=lease_until,
    )
    return record_id


# ── Two chats, through the real dispatcher ──────────────────────────────────


def test_a_second_chat_is_denied_while_the_first_chats_write_may_land(
    monkeypatch,
    slow,
    project,  # noqa: F811
):
    release, calls, _, _ = slow
    first, second = ChatSession(), ChatSession()
    hold = _time_out(monkeypatch, first)
    assert hold.shared and [r.id for r in _rows(project)] == [hold.id]

    same = _error(_call(monkeypatch, second, UNVERIFIED, ARGS))
    assert same["error_kind"] == job_holds.PENDING
    assert same["_outcome"]["outcome"] == "denied"
    assert "another chat" in same["message"]
    assert "late result" not in same["message"]  # served to the first chat only
    other = _error(_call(monkeypatch, second, UNVERIFIED, OTHER))
    assert other["error_kind"] == job_holds.CONFLICT
    assert "another chat" in other["message"]
    assert len(calls) == 1
    assert job_holds._holds(second) == {}  # never adopted into the second chat

    _land(release, hold)
    assert _rows(project) == []
    fresh = _result(_call(monkeypatch, second, UNVERIFIED, ARGS))
    assert fresh["report_id"] == "fresh-2" and "late_result" not in fresh
    assert len(calls) == 2
    # The first chat still gets its own late result once, not a second run.
    assert _result(_call(monkeypatch, first, UNVERIFIED, ARGS))["late_result"] is True
    assert len(calls) == 2


def test_a_viewer_in_another_chat_is_refused_as_a_viewer_not_by_the_hold(
    monkeypatch,
    slow,
    project,  # noqa: F811
):
    """FAIL-CLOSED-GATE-1: the role gate runs before the hold check."""
    from harness import restrictions

    _release, calls, _, _ = slow
    _time_out(monkeypatch, ChatSession())
    monkeypatch.setattr(
        restrictions,
        "capture",
        lambda _session: {"mode": "standard", "project_role": "view"},
    )
    error = _error(_call(monkeypatch, ChatSession(), UNVERIFIED, ARGS))
    assert error["error_kind"] == "project_view_only"
    assert "another chat" not in error["message"]
    assert len(calls) == 1


def test_the_denial_names_no_args_and_carries_no_fingerprint(
    monkeypatch,
    slow,
    project,  # noqa: F811
):
    hold = _time_out(monkeypatch, ChatSession(), args={"title": "Secret title"})
    error = _error(_call(monkeypatch, ChatSession(), UNVERIFIED, ARGS))
    assert error["error_kind"] == job_holds.CONFLICT
    text = repr(error)
    assert "Secret title" not in text and hold.fingerprint not in text
    assert hold.id not in text and hold.tool_use_id not in text


def test_a_write_on_an_unsaved_project_says_other_chats_are_not_told(monkeypatch, slow):
    monkeypatch.setattr(job_holds, "_binding", lambda: (None, "scratch"))
    error = _error(_call(monkeypatch, ChatSession(), UNVERIFIED, ARGS))
    assert error["error_kind"] == "tool_timeout"
    assert error["hold_note"] == job_holds.UNSHARED_NOTE


# ── The record ──────────────────────────────────────────────────────────────


def test_the_write_hold_is_recorded_with_its_tool_and_fingerprint(project):  # noqa: F811
    hold, _ = _open()
    (row,) = _rows(project)
    assert (row.id, row.tool, row.fingerprint, row.opened, row.job_id) == (
        hold.id,
        UNVERIFIED,
        "F",
        "tool_timeout",
        None,
    )
    assert job_holds._REGISTRY[hold.id] is hold
    assert job_holds.unshared_note(hold) is None


def test_other_args_from_another_chat_are_a_conflict(project):  # noqa: F811
    _open()
    kind, _ = _check(ChatSession(), fingerprint="G")
    assert kind == job_holds.CONFLICT


def test_a_failed_read_of_the_records_denies(monkeypatch, project):  # noqa: F811
    def broken(*_a, **_k):
        raise RuntimeError("db down")

    monkeypatch.setattr(job_hold_store, "active", broken)
    kind, message = _check(ChatSession())
    assert kind == job_holds.PENDING
    assert "could not be checked" in message


def test_another_tool_on_the_project_is_not_held(project):  # noqa: F811
    _open()
    assert job_holds.check(ChatSession(), "bulk_update_components", {}, "F") is None


# ── The done-callback ends it for every chat; time alone never does ─────────


@pytest.mark.parametrize("end", ["result", "exception", "cancel"])
def test_the_done_callback_ends_the_hold_for_every_chat(project, end):  # noqa: F811
    hold, future = _open()
    other = ChatSession()
    assert _check(other) is not None
    if end == "result":
        future.set_result({"report_id": "late"})
    elif end == "exception":
        future.set_exception(RuntimeError("late"))
    else:
        assert future.cancel()
    assert hold.settled.is_set()
    assert _rows(project) == []
    assert hold.id not in job_holds._REGISTRY
    assert _check(other) is None


def test_time_alone_never_clears_a_live_owners_write_hold(monkeypatch, project):  # noqa: F811
    hold, _ = _open()
    later = time.time() + 10 * job_holds.lease_seconds()
    monkeypatch.setattr(job_holds.time, "time", lambda: later)
    assert _check(ChatSession()) is not None
    job_holds.renew_tick()  # the sweep never touches this process's rows
    assert [r.id for r in _rows(project)] == [hold.id]


def test_a_failed_delete_is_finished_by_the_next_reader(monkeypatch, project):  # noqa: F811
    real = job_hold_store.delete

    def broken(_record_id):
        raise RuntimeError("db busy")

    monkeypatch.setattr(job_hold_store, "delete", broken)
    hold, future = _open()
    future.set_result({})
    assert [r.id for r in _rows(project)] == [hold.id]  # the delete failed
    monkeypatch.setattr(job_hold_store, "delete", real)
    assert _check(ChatSession()) is None  # settled: the reader deletes it
    assert _rows(project) == []


def test_the_renewer_retries_a_failed_delete_instead_of_renewing(
    monkeypatch,
    project,  # noqa: F811
):
    """A settled write hold whose delete failed is never renewed: another
    replica would otherwise be held by a live lease forever."""
    real = job_hold_store.delete
    monkeypatch.setattr(job_hold_store, "delete", lambda _id: 1 / 0)
    hold, future = _open()
    future.set_result({})
    (row,) = _rows(project)
    monkeypatch.setattr(job_hold_store, "delete", real)
    renewed = []
    monkeypatch.setattr(job_hold_store, "renew", lambda *a: renewed.append(a) or True)
    job_holds.renew_tick()
    assert renewed == [] and _rows(project) == []
    assert hold.id not in job_holds._REGISTRY


def test_a_record_deleted_by_its_callback_after_the_read_does_not_hold(
    monkeypatch,
    project,  # noqa: F811
):
    """Reader B read A's row; A's callback then deleted row and registry
    entry. B finds no registry entry, re-reads the row as gone and runs."""
    hold, future = _open()
    stale = _rows(project)
    future.set_result({})
    monkeypatch.setattr(job_hold_store, "active", lambda *_a: stale)
    assert _check(ChatSession()) is None


# ── A restart never leaves a write hold that blocks forever ─────────────────


def test_a_write_record_from_before_a_restart_holds_while_its_lease_runs(project):  # noqa: F811
    _foreign_row(project, lease_until=time.time() + 60)
    kind, message = _check(ChatSession())
    assert kind == job_holds.PENDING and "another chat" in message
    assert len(_rows(project)) == 1


def test_a_write_record_from_before_a_restart_clears_once_its_lease_lapses(
    project,  # noqa: F811
):
    _foreign_row(project, lease_until=time.time() - 1)
    assert _check(ChatSession()) is None
    assert _rows(project) == []


def test_the_renewer_sweeps_a_lapsed_write_record(project):  # noqa: F811
    _foreign_row(project, lease_until=time.time() - 1)
    job_holds.renew_tick()
    assert _rows(project) == []


def test_a_write_record_of_this_process_with_no_evidence_clears_by_its_lease(
    monkeypatch,
    project,  # noqa: F811
):
    import security

    me = security.replica_id()
    record_id = _foreign_row(project, lease_until=time.time() + 60, owner=me)
    assert _check(ChatSession()) is not None  # no registry entry: it holds
    job_hold_store.renew(record_id, me, time.time() - 1)  # nobody renews it
    assert _check(ChatSession()) is None
    assert _rows(project) == []


def test_two_readers_of_one_lapsed_record_delete_it_once(project):  # noqa: F811
    """GK B (83) 5: two replicas read the same lapsed lease; one compare-and-
    delete wins, the other deletes nothing and re-reads the row as gone."""
    record_id = _foreign_row(project, lease_until=time.time() - 1)
    stale = job_hold_store.get(record_id)
    deleted = []
    real = job_hold_store.delete_if

    def counting(*a):
        deleted.append(real(*a))
        return deleted[-1]

    import unittest.mock

    with unittest.mock.patch.object(job_hold_store, "delete_if", counting):
        assert job_holds.clear_foreign(stale, time.time())
        assert job_holds.clear_foreign(stale, time.time())
    assert deleted == [True, False]
    assert _rows(project) == []


def test_a_renewal_after_the_read_wins_over_the_lapsed_delete(project):  # noqa: F811
    """The owner renewed between a reader's read and its delete: the delete
    misses, the reader re-reads the row and holds instead of running blind."""
    owner = "replica-still-alive"
    record_id = _foreign_row(project, lease_until=time.time() - 1, owner=owner)
    stale = job_hold_store.get(record_id)
    assert job_hold_store.renew(record_id, owner, time.time() + 60)
    assert not job_holds.clear_foreign(stale, time.time())
    assert [r.id for r in _rows(project)] == [record_id]
    assert _check(ChatSession()) is not None


# ── Edges of the lease rule and of adoption (mutant survivors) ──────────────


def test_a_lapsed_record_of_an_unknown_tool_never_ends_here(project):  # noqa: F811
    record_id = _foreign_row(project, lease_until=time.time() - 1)
    record = job_hold_store.get(record_id)
    record = type(record)(**{**record.__dict__, "tool": "no_such_tool"})
    assert not job_holds.is_write_tool("no_such_tool")
    assert not job_holds._ended_with_owner(record)


def test_evidence_that_cannot_be_read_holds_the_write(monkeypatch, project):  # noqa: F811
    _foreign_row(project, lease_until=time.time() - 1)

    def broken(*_a):
        raise RuntimeError("db down")

    monkeypatch.setattr(job_holds, "clear_foreign", broken)
    assert _check(ChatSession()) is not None
    assert len(_rows(project)) == 1


QUEUE = "solve_queue_enqueue"


def _job_row(project_id, lease_until, owner):
    record_id = uuid.uuid4().hex
    job_hold_store.write(
        record_id=record_id,
        project_id=project_id,
        tool=QUEUE,
        fingerprint="F",
        job_id=None,
        opened="tool_timeout",
        opened_at=time.time() - 120,
        opened_by=None,
        owner_replica_id=owner,
        lease_until=lease_until,
    )
    return record_id


def test_a_job_hold_read_from_a_record_is_adopted_and_a_write_hold_is_not(
    project,  # noqa: F811
):
    _job_row(project, time.time() + 60, owner="another-replica")
    _foreign_row(project, lease_until=time.time() + 60)
    session = ChatSession()
    job = job_holds._record_hold(session, QUEUE, "F")
    write = job_holds._record_hold(session, UNVERIFIED, "F", adopt=False)
    assert job.foreign and write.foreign
    assert list(job_holds._holds(session).values()) == [job]


def test_a_job_record_of_this_process_with_no_evidence_is_still_adopted(
    project,  # noqa: F811
):
    """A job orphan clears only by its repeat card (issue 16), never by
    lease: the write-only lease rule must not reach it."""
    import security

    record_id = _job_row(project, time.time() - 1, owner=security.replica_id())
    session = ChatSession()
    hold = job_holds._record_hold(session, QUEUE, "F")
    assert hold.orphan and hold.id == record_id
    assert list(job_holds._holds(session).values()) == [hold]
    assert len(_rows(project, QUEUE)) == 1
