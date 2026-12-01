<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Reconciling a plan-step write ignores extra edits

Status: done (claude/aa-45-late-write-reconcile)
Model: Opus
Review: GK B
Blocked by: none
Size: M
Type: task
Source: issue 11 S4 (mp-code-review, 2026-12-01)

## What is left

Issue 11 S4 makes a plan-step write settle from its own read-back (`outcomes.project_write`, passed to `assistant_tasks.finish_step(outcome=...)`). A write that also edited other paths, or missed some, leaves its step uncertain. Two later paths still complete such a step from row checks alone:

- **Late worker.** `assistant_tasks._late_receipt` stores the late return of a timed-out tasked write when `_outcome` reads it completed. It is called from the worker's done-callback, which has no write note and no project binding. `resolve_task_step` then completes the step from that receipt (`_native_evidence`, `_verified`), even if the write also edited other paths.
- **Re-read.** `edit_card.reread` checks only the card's rows. When an uncertain step's extra edit left those rows right, a confirmed `resolve_task_step(completed)` completes it.

Both need the user's destructive confirmation (`resolve_task_step`), so the model's word alone never completes the step. A3.6 still asks that extra edits cannot read complete.

## Acceptance

- A timed-out tasked write whose late return also edited another class leaves no late receipt that completes the step. Either read the write back where the note is still held, or store no late receipt for a write tool whose read-back is not done.
- An uncertain step whose write had extra edits reconciles only with the extra paths named to the user, or not at all.

## Comments

### 2026-12-01: built (claude/aa-45-late-write-reconcile)

- Late worker: at a tasked write's timeout the loop hands `assistant_tasks.read_late_write` a reader over the call's own write note, run in the worker's context. The done-callback reads the late return back outside the task lock, releases the note, and stores a late receipt only when that read-back reads completed. A write the read-back covers stores none without a block (fail closed).
- Re-read: `finish_step` keeps the write read-back's verdict (`write_outcome`); a step whose write changed paths it did not name (`extra_edits`, `not_as_requested`) never completes by re-reading its rows, and the refusal names those paths for the user. Retry clears it.
- An uncertain read-back (it cannot tell what else the write changed) also blocks the re-read. A partial write with rows not done and no extra paths still re-reads.
- While a late return is being read back, the step's worker still counts as running, so a reconcile then is refused (`task_step_running`) and never re-runs the write.
- Out of scope: edit-card write tools that take no write note (`update_component`, `apply_*`, any call in a checked turn) keep today's late receipt and re-read; their read-back is issues 40–43.
- Tests: `tests/assurance_acceptance/test_p3_late_write_reconcile.py`.
