<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# P6: bounded reviewer, approved history and recovery

Status: ready-for-agent; audit 2026-11-19: reviewer and assurance recovery merged; left: general task and effect recovery, A6.6; partly done, checked 2026-12-30; left: Reviewer and assurance recovery work, but recovery for general tasks and effects and the final status audit are left.
Progress: harness/reviewer.py and assurance_recovery.py shipped; general task and effect recovery pending
Type: task
Blocked by: 03, 06; live-voice issue 09 for durable restarts

Read the [spec](../spec.md), [test matrix](../test-plan.md),
[plan](../../../docs/superpowers/plans/2026-10-10-assistant-answer-assurance.md)
and harness README. Design status/review is in the plan; readiness is subject to
the listed dependencies and reviewed contract, not implementation certification.

## Scope

Use a neutral read-only reviewer for configured interpretation risks with limited scoped evidence; no tools and no deterministic override. Share one repair limit and cumulative budget. Reviewer failure withholds interpretation and retains factual fallback. Enforce approved-only public reload/summaries/export/TTS, trace pairing/retention, context compaction/provider portability, permission-aware caches and atomic replay-safe publication.

## Test-first acceptance

Required case groups: **A6.1–A6.5** in the shared test matrix. Start with a failing
public-seam tracer, implement minimally, run green and relevant regressions.
Use independent numerical fixtures and isolated authorized projects; preserve
provider-neutral handlers, ordinary safety gates and cumulative budgets.
Record every required case as executable/passed/red/pending with a reason.
Opt-in skip or schema reachability is not behavior coverage. No paid APIs are
needed to start these deterministic slices.

## Completion and handoff

Done only when the required behavioral cases and dependencies pass, every
affected public channel uses the same approved contract, and regression/style/
schema/UI checks pass. Append commands, exact red/green counts, policy version,
remaining blockers and next runnable tracer to [handoff](../session-handoff.md).

## Comments

### Proposed reliability revision

P6 also requires A6.6: preserve request constraints and metric/formula/profile versions across compaction/provider switches; gate notifications/task completion and stale caches. Coordinate tickets 09–11.

See the [reliability contract](../reliability-contract.md). Original approval
does not cover these additions; review/freeze them before implementation.

### 2026-10-11 — shared harness implementation

Immutable retained raw evidence now recalculates after disk reload and foreground edits, with fresh ownership/ACL checks and exact historical scope. A single optional bounded read-only reviewer can admit qualitative cited interpretations only after deterministic checks; numeric prose is withheld. Failures preserve checked facts. The configured model is not an independent expert, and unknown/late usage lacks a durable billing reservation. General conversational constraint recovery and independent domain review remain pending.

See [implementation status](../implementation-status.md), [contracts](../harness-contracts.md) and [coverage ledger](../coverage-ledger.md). The whole ticket remains open; no independent review verdict is inherited by this extension.


### User-facing checked pilot (2026-10-11)

The user selected an explicit chat opt-in. The control reads current server
capabilities, requests the existing strict publication contract and retains
checking through retry/edit/clarification/queue/Live paths. It cannot disable
server-required strict mode or silently downgrade after rollback. Unavailable
checked history has a conservative retry requirement without approval; async
rewinds reject changed generations, including project round trips.

Final source integrates master `baa3a95e`. The selected shared backend gate
passes 1,097 / seven skips; complete frontend passes 3,686 / 313 files. Native
Chromium with mocked API responses checks keyboard/SSE/digest/rollback at a
380-pixel panel width. Build, 229-tool inventory and touched-file style pass.
See [validation](../checked-opt-in-validation.json), [coverage ledger](../coverage-ledger.md)
and [activation/rollback](../checked-opt-in-runbook.md). No paid calls, full-backend
fresh run, independent domain approval or full-device/calibration release claim.
Global deployment remains disabled and this whole phase issue stays open.


### 2026-10-19 — recovered source and reviewer usage gate

Published plans, phased tests and implementations were recovered from master, rather than recreated. Three new public-boundary cases reproduced reviewer approval with missing input/output or cache-only usage. The bounded fix requires explicit input/output counts, charges known usage and withholds interpretations while retaining facts. Fresh local validation: 65 harness tests, 54 phased acceptance cases, 133 expanded evaluation cases, 204 related regressions/four opt-in skips, and 62 frontend cases passed; production build and touched-file Ruff passed. Selections are not added as unique coverage. See `docs/superpowers/qa/2026-10-19-assurance-reviewer-usage.md` and `.scratch/assistant-assurance/reviewer-usage-validation.json` for commands/source hashes/limits. No paid calls or independent domain approval; whole-phase requirements remain open.
