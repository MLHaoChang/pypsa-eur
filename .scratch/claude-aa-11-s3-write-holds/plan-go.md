<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Issue 11 S3: timed-out untasked writes hold (plan GO, GK B (77), 2026-12-01)

Plan: on a timeout of an untasked, non-external call of an effectful non-job tool
(effect_map.EFFECTS, 181 tools), job_holds opens an in-memory "tool_timeout" hold
keyed (binding, tool); check() refuses same args as operation_pending and other args
as operation_conflict; a done-callback clears it and publishes the late result.

GK B conditions:
- Q1 option 1: hold per (binding, tool). PR body says whether a second chat on the
  same project is held; if not (session._holds is per session), name it as a known gap
  (the write commit lock serializes the writes themselves).
- Q2 option 1, changed: the stored late result is served instead of a handler run only
  to a same-fingerprint call in the same user turn (a model retry), once. After the next
  user message the record is dropped; the one-line note says the effect already landed,
  and same args then run as a new operation (contract §4). Tests: same-turn retry gets
  the stored block and the handler runs once; after a new user message, it runs again.
- Served outcome: read_back/snapshot tools re-run their adapter on the request thread
  when served; "uncertain"/late_result only where it cannot run; outcomes.unverified for
  unverified tools; a late exception is failed or uncertain, never completed.
- Callback: drop the hold first, in try/finally (test an error while publishing still
  clears it); it takes session._lock itself and calls nothing while holding it
  (LISTENER-OUTSIDE-LOCK-1; re-entrant listener test with a bounded acquire); cover a
  future already done at add_done_callback (runs in the caller's thread, still clears).
- No sleeps (Event pattern, test_p3_job_holds.py:59); mutants on job_holds and loop;
  tasked and external calls open no hold; job tools keep their path. In-memory comment:
  sessions are replica-bound; a restart kills the orphaned worker.
