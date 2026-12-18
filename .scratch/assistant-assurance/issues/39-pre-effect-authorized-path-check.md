<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Pre-effect authorized-path check for ordinary writes

Status: done. (a) #2248 (write-epoch seqlock) and (b) #2256 (`harness/write_gate.py`, row-write backup and roll-back) merged 2026-12-02; leftovers in [issue 49](49-write-gate-checked-turn-and-change-log.md).
Model: Opus
Review: GK B (plan first: the staging design per family)
Blocked by: none
Size: L
Type: task
Source: issue 11 S1 (GK B (77) ruling on the A3.5 clause, 2026-12-01)

## What is left

Reliability contract §4 asks admission to enforce "authorized effect bounds"; test-plan A3.5 lists "unauthorized changed paths ... block before effects". On master this holds before the effect only for a read_only restriction and the strict `update_component` contract (`harness/effects.py`). For ordinary write tools, a handler that writes more than its arguments say is caught only after the write: `extra_edits` makes the outcome partial (`harness/outcomes.py`, `tests/assurance_acceptance/test_p3_raise_and_extra.py`).

GK B (77): a check derived from the confirmed arguments cannot fail, because the confirmation already binds them. The overreach is a handler writing beyond its arguments. Design question: how can it be stopped before commit, for example by writing to a staged copy whose changed paths are compared against the authorized set before commit, per family?

Issue 11 stays open on this clause until this lands or the coordinator splits it off.

## Comments

### 2026-12-02: owner decision and plan (option 1, two PRs)

The owner chose refuse-and-roll-back (coordinator Q C, option 1). GK B (78) gave plan GO for two PRs:

- (a) `claude/aa-39a-exports-take-lock`: every durable reader of the network takes its context's `mutation_lock` and reads `ctx.network` inside it, so it cannot capture a write that is then rolled back. These are the NetCDF/CSV/Excel/MATPOWER exports (and the chat export tools that call them), the results workbook and its views, and the report evidence (`network_chapters.read_sources`, `reports._grid_risk_source`, `chart_snapshots.active_solve_fingerprint`). Save, snapshot, undo push and solves already lock. The network GET routes stay lock-free (read-never-locks, not durable).
- (b) the gate: under the held lock, back up the network (`n.copy()`) and user series, run the row-write handler in place, and restore the backup when the diff finds unauthorized paths (`denied` / `unauthorized_paths`). Above a measured size cap it falls back to today's partial with `reason: "unstaged_size_cap"`. GK B's forward note: the thread that holds the lock must be the one that runs the handler (handlers run on worker threads).

### 2026-12-02: (a) reworked to a write-epoch seqlock (GK B (78) option A)

Blocking on `mutation_lock` would stall exports for a whole solve and make a long workbook build block runner writes, so (a) no longer takes it. Each project context carries a `write_epoch` (`services/project_context.WriteEpoch`, carried forward with `mutation_lock`). Every durable reader goes through `services/network_read.ctx_read(ctx, fn)`: wait (≤5 s) for an even epoch, resolve `ctx.network` inside the window, read, re-check; a moved epoch (or an exception while it moved) is read once more, then 409 `network_busy`. Readers: the four file exports, the results workbook and its views, `network_chapters.read_sources`, `reports._grid_risk_source`, `chart_snapshots.active_solve_fingerprint` and `harness/run_report.py` (`harness_source`). Nothing bumps the epoch until (b): its gate calls `begin()` before the backup and `end()` in a `finally` after commit or restore. Non-gated edits overlapping an export stay as today.
