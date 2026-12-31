<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Required effect guards and independent completion verification

Status: ready-for-agent; not done. Slices S1–S4 (2026-12-01) landed the effect map and guard order, the unverified outcome, write holds and task-resolution evidence. A3.5 "unauthorized changed paths block before effects": pre-effect clause done for row writes (#2256, [issue 39](39-pre-effect-authorized-path-check.md)); rest in [issue 49](49-write-gate-checked-turn-and-change-log.md). Also open: a second chat on the same project is not write-held (S3 gap, [issue 46](46-second-chat-write-hold.md)). Reconciling a plan-step write by its late return or a re-read now honours its read-back ([issue 45](45-tasked-late-write-reconcile-extra-edits.md), done); partly done (#2256), checked 2026-12-30; left: Many assistant actions that change things still do not check afterwards that the change happened.
Model: Opus
Progress: A3.6 covered (S2–S4); A3.5 pre-effect clause done for row writes (#2256); rest in 49; A6.6 offer path and A7.7 per-operation mapping report from S1 (`python -m harness.effect_map`; 192 of 212 operations unverified)
Type: task
Blocked by: reliability contract review; 01 for guard/receipt schemas; 04 for outcomes

## Scope

Implement [reliability contract](../reliability-contract.md) section 4 across
P0/P3/P6/P7. Add mandatory precondition guards separate from existing courtesy
validators. Enforce offered schemas, request scope, domain bounds, confirmed
arguments and revisions. Read back effects against authorized changed paths and
bind receipts to operation/arguments/before-after revisions. Extend existing
task/job idempotency to untasked effects; reconcile timeout workers before retry.
Require effect evidence for task resolution, never model-authored completion alone.

## Test-first acceptance

Required groups: **A3.5, A3.6, A6.6, A7.7** in [test matrix](../test-plan.md).
Missing/raising mandatory guard must result in zero handler calls. Test unchanged
ordinary confirmations, altered payloads after approval, post-wait revision change,
partial/extra writes, successful return with wrong read-back, conflicting operation
IDs, late timeout completion and model-supplied reconciliation. Real isolated
service/state fixtures exercise effects and preserve no-replay guarantees.

## Completion and handoff

Done only when every released effectful operation (including legacy read-tier
exports) has guard/postcondition mappings and required cases pass across ordinary
dispatch, tasks and supported providers. Reuse current locks/stores, run relevant
auth/confirmation/task/job regressions and update [ledger](../coverage-ledger.md)
and [handoff](../session-handoff.md). Added guard requirements are currently pending.

## Comments

Existing advisory validator exceptions do not establish unsafe handler behavior;
handlers retain their own checks. This ticket adds explicit required policy gates
and outcome verification without promoting a courtesy check into the authority.

### 2026-10-11 — shared harness implementation

The strict allowlist now admits only an exact enabled static-input update contract, with argument snapshot, confirmation, project/input revision checks, pre-handler durable reservation and independently prepared/read-back postconditions. Late-worker tests prohibit hidden replay and publication while an effect is pending; completed-ID retries avoid extra dirty/undo work. All other unmapped strict mutations are refused. General per-tool guard maps, durable jobs/outboxes and distributed runtime remain pending.

See [implementation status](../implementation-status.md), [contracts](../harness-contracts.md) and [coverage ledger](../coverage-ledger.md). The whole ticket remains open; no independent review verdict is inherited by this extension.

### 2026-11-05: triage sweep (AA-FILL-2), role ready-for-agent

Was: `needs-triage`. Files: `pypsa-gui/backend/harness/` guard/receipt code, `services/chat_tools.py` dispatch, task/job idempotency stores. Blockers: 04 (action and job outcomes; ready, a live session touches it, so start after it lands); 01 is done. Reviewer: GK B.

## Audit (2026-11-25)

- 2026-11-25 audit: #1204 read merged via GitHub; guards.py, job_holds.py and test_p3_required_guards.py exist on origin/master 87a634f4; the old '#119' reference was truncated and not verified; left items not found in code or checked, so not marked done.

### 2026-12-01: slices S1–S4 (GK B (77))

- S1 (#2188): every released operation has an `EFFECTS` entry in `harness/effect_map.py`, and the required guard runs before the courtesy validator.
- S2: a tool with no read-back reads `unverified`, and its plan rolls up "done, not checked".
- S3: write holds (`harness/job_holds.py`): a timed-out write denies the same and other args until its result lands, and serves it once.
- S4: `test_p3_resolution_evidence.py` (A3.6). A plan step resolves only from effect evidence. A tasked write whose own read-back is partial (extra edits, rows not done) or uncertain leaves its step uncertain (`finish_step(outcome=...)`).
- A3.5 pre-effect clause done for row writes (#2256, [issue 39](39-pre-effect-authorized-path-check.md)); rest in [issue 49](49-write-gate-checked-turn-and-change-log.md).

**2026-12-18 audit (still open).** Issues 46 and 49 are done. Missing: guard/read-back mappings for the remaining unverified effectful operations (192 of 212 at last count) and issue 46b (a timed-out write holds only its own tool, needs-triage).
