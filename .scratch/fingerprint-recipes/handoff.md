# Hand-off: FP-OLD-1, finance-2/05 and dc/17 (from session_01G7qCumveKaenvnNjCeQYGL)

## Owner decisions (2026-12-09)
- FP-OLD-1: accept old fingerprints through a shared helper with an ordered, versioned recipe list, covering all ~25 sites (`compare-sites.md`). It lands as its own PR first, with an immutable old-recipe fixture.
- FP-COPY-1: dc/17, option B: skip exact `user_ts` copies, under GK B's B1–B5. They share FP-OLD-1's recipe list.

## Reviewer conditions already given
**GK B on 05:**
- F1: keep `finance.currency` in the solve fingerprint (done here through `commercial.binding.project_currency`). Once #2485 merges, derive the kept keys from `field_tags.FINANCE_TAGS` (cls != "commercial").
- F2: no flip, which is now FP-OLD-1.
- F3: a finance edit stales the IC only, and one IC run clears it (done: the live test in `tests/test_finance_not_in_solve_fingerprint.py`).
- F4: the adequacy plan hash (`adequacy/report.py`, which also hashes finance) is out of scope; file it as a follow-up issue for GK A.
- Run mutants on each changed fingerprint function.

**GK A on 05:**
1. Prove the LP is unchanged by a finance edit (done: the re-solve objective is equal in the live test).
2. Say in the PR body that results.py:~2503 reads `cfg.finance` inside the IC build, which is keyed by the IC's own `finance` part, so it can't serve a stale figure.

**GK B on dc/17 (B1–B5):**
- B1: exact equality only.
- B2: skip only when the entry's whole index equals the current snapshots and its values equal the network's column for the same component, attribute and asset; a longer profile stays hashed.
- B3: one versioned recipe list shared with FP-OLD-1; stored fixtures are never edited.
- B4: tests: the template repro (solve, save, still fresh), an API-queued solve, a one-value edit to a seeded entry going stale, a longer-than-window entry staying hashed. Run each alone in a fresh subprocess, and kill each line.
- B5: no new lock, one column compare per entry.

## State of the branches
- `claude/finance-out-of-solve-fingerprint`: `_solve_read_config` in `services/workflow_tools.py` plus `tests/test_finance_not_in_solve_fingerprint.py` (master literals computed on 51c3a9cb). Known red: `tests/test_input_fingerprint_one_walk.py::test_one_walk_gives_masters_digests[full_year]`. Its template (`eh_concentrator_staged`) ships finance inputs, so its pinned master digest moves. Under FP-OLD-1 that test should check the v1 recipe against the master literal, never an edited literal.
- `claude/user-ts-save-fingerprint`: the diagnosis only (`dc/issues/17-*.md`). The cause: a save's `_backup_network_ts_to_user_ts` (projects.py ~3379, solve_queue.py ~1916) seeds `ctx.user_ts`, which `_network_input_fingerprint` hashes as its tail (workflow_tools.py ~836).
- The issue files' `## Comments` hold the diagnoses: finance-2/05 on the 05 branch, dc/17 on the dc/17 branch.
- The coordinator note on #2483: `eh_review` still returns stale:true after a solve, and the chat tool reads that flag. Check whether dc/17's cause covers it; if not, note it as a follow-up.

## Stay out of
See the original brief. projects.py belongs to PIO 06; B needs no write-side hook, so it should not need that file.
