<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# AA issue 39 hand-off (session_01G7qCunEFjSxCi72wvQNmV6), 2026-12-02

Owner decision (coordinator Q C, 2026-12-02): option 1, refuse and roll back, as two PRs. (a) durable readers can't capture a chat write that is rolled back; (b) the backup/restore gate with a size-cap fallback to partial (`reason: "unstaged_size_cap"`).

## State

- Branch `claude/aa-39a-exports-take-lock` at 96e6c56b, pushed, no PR.
  - Nine readers take `ctx.mutation_lock` and read `ctx.network` inside it: io.py x4, results workbook and its views, `network_chapters.read_sources`, `reports._grid_risk_source`, `chart_snapshots.active_solve_fingerprint`.
  - `report_charts.add_report_chart` reads the fingerprint via `run_in_threadpool`.
  - Tests: `tests/assurance_acceptance/test_p3_exports_take_lock.py`, 11 tests, red on master and green on the branch. They work by swapping the context's class for one whose `network` property records `mutation_lock._is_owned()`. Two tests that injected their network were updated to inject a context: `test_export_formula_injection.py`, `test_report_grid_risk.py`.
  - Release-note fragment and an issue 39 comment are in.
- **Open design question to GK B (78), sent 2026-12-02.** mp-code-review found that a blocking mutation_lock is wrong for these readers:
  1. Solves hold the lock for the whole solve, so exports, report generation and chat export tools would wait for minutes.
  2. The workbook build holds the lock for a long time, so runner/envelope writes give up after 5 s.
  - Options sent: A, a write-epoch seqlock (recommended); B, a separate `write_gate` lock with a bounded wait; C, mutation_lock with a bounded wait and a 409. Rework (a) to whatever GK B picks before opening the PR.
  - Also add the missed reader `harness/run_report.py:123` (`harness_source` → `research.fuel_prices(network)`).
- Mutant run for (a) was started at 28e382c0. If `.scratch/claude-aa-39a-exports-take-lock/mutants.md` exists, it predates the rework: redo it.

## GK B conditions

- (a), GK B (78) plan GO: (1) lock the ctx you read; (2) n resolved inside, one mutant per builder; (3) order mutation_lock → `_netcdf_io_lock`; (4) no acquire in an async def; (5) byte-equal regression; (6) PR body lists the audit grep and the readers left out (network GETs: read-never-locks, not durable).
- (b), plan first to GK B, covering:
  - restore fidelity, including `n.meta` and the custom attributes `n.copy()` may drop (lock audit list: solver `_objective*`, `_ic_*`, `_snapshots_data`, …; `workflow_tools._network_copy` deep-copies only with `_model`);
  - restore on raise;
  - `denied`/`unauthorized_paths`, with no dirty bump and no undo entry;
  - a measured size cap;
  - the thread holding the lock must be the one that runs the handler (handlers run on `_TOOL_EXECUTOR` workers; AA 45 `_WORKERS`), or (b) shows why it can't deadlock.

Lock audit: see the issue 39 comment and the GK B messages. Save/snapshot/undo push/solves already lock. The network GET routes are lock-free by design.
