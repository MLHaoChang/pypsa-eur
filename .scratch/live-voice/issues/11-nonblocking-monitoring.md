<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Nonblocking domain jobs, recoverable monitoring and results refresh

Status: done (#1543, #1548, #1550, #1556, #2155, #2166; follow-ups 18, 19, 20 done; 11e known limits filed as 23)
Type: task
Blocked by: 02, 08, 09 (all done); nothing else

Implement steps 4 and 6 of [the plan](../../../docs/superpowers/plans/2026-10-10-live-voice-conversation.md)
following [coverage contract](../application-coverage.md). Inventory asynchronous
workers and create neutral adapters for solves, simulation/AC-PF, GridSpine,
FMEA/adequacy/Monte Carlo/frontier/coupling and other discovered families. Include
identity/ACL, status/phase/progress cursor, timestamps, input/result revision,
warnings, terminal outcome and verified cancellation.

Fix the solver-log bridge holding the sole turn until foreground simulation/AC-PF
completion: return stable handles, detach observation and release the lease.
A pending queue is insufficient. Preserve completion semantics and conflicting-
mutation locks. Separate Stop speaking/monitoring and Cancel task/job.

Use authenticated versioned events/cursors/snapshots with deduplicated recovery.
Completion refreshes matching result revisions without overriding newer navigation.
No model turns for polling/notifications. Extend closed event contracts explicitly
with tests or document a neutral separate envelope. Done when a slow job permits
an answered read before completion, every adapter passes lifecycle/cancellation/
recovery, event gaps/duplicates recover, stale updates cannot cross projects/views,
and UI/results match authoritative artifacts for every workload.

## Comments

2026-10-11: D-I1 first slice — `_dispatch_real_tool_call` no longer awaits
`solver_log_bridge` for `run_simulation` / `run_ac_pf_stage`. Tool result is the
started handle (`status=started`, `running`, `monitor=get_simulation_status`);
the turn and utterance lease release while the worker continues. Tests:
`tests/test_nonblocking_foreground_solve_d_i1.py` (3 passed). Still open: detached
progress SSE, full domain adapters, wait_for_job for foreground solves, D-I2
cursor recovery, D-C1 multi-family monitoring.

2026-10-11: Detached progress buffer — `start_detached_solver_monitor` runs
`solver_log_bridge` on a daemon thread into a session ring (tool_progress-shaped
payloads); drain via `session.drain_detached_progress()`. No new SSE frame names.
Tests: `tests/test_nonblocking_detached_progress_d_i1b.py` (3 passed). Still open:
emitting progress on an open stream, domain adapters, wait_for_job, D-I2/D-C1.

2026-10-11: Progress observer SSE — `GET /api/chat/{session_id}/progress`
drains the detached ring as existing `tool_progress` frames; stays open while
the monitor is active; ownership/replica gates match /confirm. Tests:
`tests/test_nonblocking_progress_observer_d_i1c.py` (3 passed). Still open:
frontend observer subscription, domain adapters, wait_for_job, D-I2/D-C1.

2026-10-11: Frontend progress subscription — `createChatProgressStream` GETs
the observer; ChatPanel opens it on `tool_result.detached_progress` and
appends `tool_progress` into the store. Cleared on project switch / new chat /
unmount. Tests: `chat.test.ts` + `ChatPanel.detachedProgress.test.tsx`. Still
open: domain adapters, wait_for_job, D-I2/D-C1.

2026-10-11: Foreground `wait_for_job` — handoff mints `fg:…` handles via
`harness/job_adapters.py`; `wait_for_job` polls solver status with the same
bounded contract as queue jobs (timeout/cancel leave the solve running).
Tests: `tests/test_nonblocking_wait_for_foreground_d_i1d.py` (4 passed).
Still open: other domain adapters, D-I2 cursor recovery, D-C1.

2026-10-11: Adequacy/study `wait_for_job` — handoff mints `ad:…` handles for
`run_fmea_sweep` / frontier / mc / coupling / margin / eh / investment_case;
`wait_for_job` polls `solver_state[study_key]` (terminal done/failed/aborted/
refused). GridSpine remains on solve-queue UUIDs. Tests:
`tests/test_nonblocking_wait_for_study_d_i1e.py` (4 passed). Still open:
report-job adapter (`rpt:`), D-I2 cursor recovery, D-C1.

2026-10-11: D-C1 multi-family monitoring — fake slow `fg:`, `ad:` and `rpt:`
handles run together. A `wait_for_job` on any one family completes only that
family; the others stay `running` and time out on `timeout_seconds=0` probes. While
the wait is in flight `get_simulation_status`, `ui_open_panel` (navigate event) and
`list_project_runs` answer immediately through `_dispatch_real_tool_call`.
Cancelling the wait (`wait_cancelled`) stops no family. Tests:
`tests/test_nonblocking_multi_family_d_c1.py` (5 passed, repeated for
flakiness). No real solves. Foreground completion now also publishes a run
(issue 06). Still open: GridSpine/solve-queue family in the same matrix,
real-worker (not state-flip) multi-family run, D-I2 recovery across families,
UI/result matching per workload.

2026-11-14: 11a, the neutral job contract. `harness/job_adapters.job_status` gives one
view for `fg:`, `ad:`, `rpt:` and solve-queue UUIDs (GridSpine included, through the
queue's own ACL). The view carries identity, status, phase, progress, a per-job cursor
that moves only on a change, created/started/updated/finished timestamps, the input
revision (`network_revision` at handoff), the result revision on success, warnings and
the outcome (succeeded/failed/cancelled/refused/not_met/interrupted/unknown).
`cancel_job` calls each family's existing abort only while the handle's own worker
still owns its record, then reports the verified result. Tests:
`tests/test_lv11a_job_contract.py`. No tool-list change yet. Still open: 11b (the
`cancel_job` tool, Stop monitoring, plan-step solve handoff) and 11c (versioned SSE,
snapshot recovery, results refresh).

2026-11-14: GK B (59) plan GO for the 11a/11b/11c split, with conditions:
- Q1: 11c adds an explicit `job_snapshot` frame. test_harness_layout and the
  frontend's frame handling are extended in the same PR, plus a test that a client on
  the old cursor path misses nothing it needs.
- Q2: `cancel_job` takes the strictest tier among the aborts it can reach (resolved by
  family) and is never looser than `abort_simulation`. A queue/GridSpine cancel through
  chat with no existing chat tier gets the strictest existing abort tier and a
  control-matrix row.
- A1: the queue adapter uses `routers.solve_queue._visible_job_or_404`, never a copy.
  The matrix covers 4 families × {view, cancel} × {own, foreign actor, foreign
  project}; a foreign caller is refused with a structured kind. Each family's check is
  mutated on its own.
- A2: the ack reports what really happened. A job that succeeds before the abort lands
  reads `succeeded`; past the bound it reads `cancel_requested`; both races are tested.
  The re-read holds no project lock or lease, and its bound is a named constant.
- A3: an unrecognised raw status fails closed (never `succeeded`), tested per family.
- A4: the input revision is captured at start, never computed at view time. A family
  that records none reports None plus a reason. An edit mid-job leaves it unchanged.
- A5: the `wait_for_job` outputs for fg:/ad:/rpt: are unchanged (pinned), and queue
  UUIDs keep their path.
- A6: no tool-list change; `assistant_inventory.py --check` and
  `assistant_route_parity.py --check` run at the trial merge.
- A7: mutants on the ACL guards, the outcome mapping, the cancel ack's terminal check and
  the start-time revision capture.
- B1: the new POST route runs test_route_chat_disposition, test_project_route_acl_policy,
  test_write_surface_lock_policy, test_golden_coverage and the control matrix. Stop
  monitoring is idempotent and closes only this session's observer; a second session
  watching the same job keeps receiving.
- B2: in the task_path hand-off, the plan step still gets its result through the wait,
  and step accounting is unchanged. Tested for a step solve that finishes, one that
  fails, and one that is cancelled.
- B3: new kinds go only in the branch's tool-error-kinds.d fragment; the manifest test
  and ChatPanel.manifest run.
- C1: a snapshot is ACL-filtered by the requesting session's actor and project through
  the 11a adapters. A cursor or Last-Event-ID from another session is refused. An epoch
  change gives a snapshot, never a silent replay from 0.
- C2: dedupe by (epoch, seq) is tested across a reconnect.
- C3: results refresh on a terminal outcome only when the project and run revision
  match. Tested: navigation after the job started (no navigation, no foreign
  invalidation), and cancelled or failed outcomes (no refresh).
- Each PR that touches the frontend goes to UX too.

2026-11-16: GK B (59) plan GO for 11c, split 11c-1 (backend) and 11c-2 (frontend, plus UX).
- (a) A foreign epoch gets 409 `progress_cursor_foreign`, with nothing streamed. A
  malformed id gets 400 `invalid_progress_cursor`. Both are tested.
- (b) The terminal event is a progress item (`job_terminal`), not a second snapshot.
- E1: a restart is the main C1 case. An epoch from before a rehydrate must give
  `job_snapshot`, and a truly foreign id gives 409. Built as signed epochs
  (`harness/progress_ids.py`): there is no stored set, so nothing is evicted.
- E2: replay is ACL-filtered too. A replayed `job_terminal` re-reads the job through
  `job_status` for the requesting actor at send time.
- E3: Last-Event-ID wins over `?cursor=` (pinned).
- E4: mutants on each snapshot filter (actor, project), the past-epoch check, the gap
  check and the id parser.
- E5: test_harness_layout, the manifest test, ChatPanel.manifest and the three smoke
  `--check`s run at the trial merge.
- R1: C3 compares job.input_revision with the same quantity it was captured from. A
  job with input_revision None gets no auto-refresh.
- R2: the high-water mark is per (session, epoch), and a snapshot resets it. Backoff is
  bounded and stops when the monitor is inactive or after Stop monitoring.
- R3: pressing Stop monitoring POSTs /progress/stop, closes the stream, and makes no
  cancel call.

2026-11-16: UX (21) conditions for 11c-2:
1. Visible text: "Stop monitoring" with "the job keeps running" beside it; Cancel stays
   the separate card. No engine or tool ids in either label.
2. After a Stop the line reads "Not monitoring. The job is still running."; the
   control goes away or becomes a way to watch again.
3. A snapshot after a gap is announced in one muted line, never as a duplicate line.
4. The in-place results refresh shows no toast and leaves no stale "refreshed" mark
   in the mismatch cases.
- Shots: the line with Stop monitoring, the state after Stop, and the card next to
  Cancel, in Guided and Expert.

2026-11-17: GK B (60) plan GO for 11c-2. After Stop the button is removed (option A); "Watch
again" is a follow-up if UX wants it. Conditions:
- F1: a stream that stops by itself (tries used up, a 400, a second 409) no longer reads
  "monitoring"; a muted terminal line shows and no timer is left. Each cause tested.
- F2: close(), unmount and a session switch clear the backoff timer and abort the fetch.
- F3: the reconnect after a foreign 409 drops the refused epoch's mark (tested, mutant).
- F4: a snapshot below the mark resets it; mutants on `<=`, the per-epoch key and the reset.
- F5: the C3 matrix adds a rename (fails closed) and input_revision 0; each clause has a
  row where only it fails, and a mutant that row kills.
- F6: a failing stop POST still closes the stream, cancels nothing, throws nothing.
- F7: the button has an accessible name, works by keyboard, and its state is words.
- F8: at the trial merge, tsc, the manifest tests and the inventory, route-parity and
  control-matrix checks.

- 2026-11-23 status sweep: landed in #1543 (0ed6dd9f5b); #1548 (53a7765760); #1550 (051ac658dc); #1556 (537876d32b): 11a, 11b, 11c-1, 11c-2. Remains: adapters for all families, wait_for_job, D-I2, D-C1.

## Audit (2026-11-28)

- 2026-11-28 audit: `job_adapters.py` carries ForegroundJob, StudyJob and ReportJobHandle with `wait_foreground_job`, `wait_study_job`, `wait_report_job` and `_Cursor`; AA 04 S7 maps `wait_for_job` on `ad:`, `rpt:` and queue jobs. The Status line of 2026-11-19 listed wait_for_job as left; that part is done. Left: (1) put solve-queue and GridSpine in the D-C1 multi-family matrix, (2) D-I2 cursor recovery across families (gaps, duplicates, reordering), (3) the follow-ups filed from #1556 (18 secret key, 19 Expert Progress block twice, 20 clean proxy close). The next step is a plan to GK B, so the session starts with a plan. Model: opus. Nothing blocks it.

- 2026-11-30, 11e (#2166), known limits GK B accepted at review: (1) `_SERVED`, the per-session cursor floor table, is bounded across all sessions, so one session's churn can evict another's floor; that reader may then be served a cursor at or below one it was served before, which the client's per-job guard drops. (2) A session's watch and floor slots are not cleaned when the chat session ends; they age out of the bounded tables.

- 2026-12-01 close-out: the three parts the 2026-11-28 audit left are on master. (1) Solve-queue and GridSpine in the D-C1 matrix: 11d (#2155, `tests/test_nonblocking_queue_family_d_c1.py`, the queue's real dispatcher threads). (2) D-I2 cursor recovery across families (gaps, duplicates, reordering): 11e (#2166, `tests/test_nonblocking_cursor_recovery_cross_family_d_i2.py`). (3) Follow-ups 18 (#2170), 19 (#2172), 20 (#2173). The two known limits GK B accepted at the 11e review are filed as `23-progress-cursor-tables-shared-and-not-released.md`.
