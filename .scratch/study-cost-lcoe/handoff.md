<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Hand-off: study cost and cost per MWh, PR #3060 (2026-12-22, third session)

Branch `claude/study-cost-lcoe-1222`, PR #3060, code complete. No OK received yet, no open NOT OK. `definition.md` holds the definition, the owner's decisions (STUDY-LCOE-1 to -3, also in `docs/agents/owner-decisions.md`) and L1–L8.

## Done

- All of vitest: 6,276 of 6,277 passed; the one failure was a file edited during the run, and it passes. After the later wording changes: `pages/results` and `pages/hubDesign`, 3,632 passed.
- `test_study_cost_templates.py` and `test_study_cost_basis.py`: 66 passed on the last code. `prepush.sh` was cut off after tsc and the contract step (both passed; its format finding is fixed).
- Affected backend set, by a local list of 259 files: 113 files passed when last counted, two failed and are fixed (`test_adequacy_abort`, `test_eh_front_stage`). It ran while the code changed, and it did not finish. `.scratch/claude-study-cost-lcoe-1222/affected-tests.txt` has the result per file (0 = passed). CI runs the rest.
- `mp-code-review`, both axes; findings fixed.
- CO2 prices of all six staged templates: in the PR body.
- GK A (68) answered: pins and severities are right. Its conditions (energy literals for the product sites, tests at the thresholds, save and reload, the owner decisions recorded, `energy_cost_rows` filed) are built, in d6cef1f6.

## Left

1. **Mutants (L8)**, restarted on d6cef1f6 and not finished. Run `scripts/coord/mutants.py` in a separate worktree:
   - `solve_basis`, `front`, `eh_review`, `levers` with `test_study_cost_basis.py`. Older code: `redundancy` 4 of 4 and `frontier` 1 of 1 killed; `eh_report` 5 of 6, the sixth now has a test; `eh_review` and `levers` 3 survivors each, now with tests.
   - `reports/evidence` with `test_report_evidence.py`. Line 456 `if … → if False` survives there; `test_study_cost_basis.py` tests that reason.
   - `eh_study` with `test_eh_study_cost_not_established.py`; `solver/assumptions` with `test_te2e18_objective_basis.py`.
   - GK A's three named mutants by hand: discount dropped from the shed only, years dropped from the energy only, years instead of F.
   Then fill in the Mutants section of the PR body.
2. Send the final head to GK A (68) session_01G7qCujgWwziEJA7eXPLJ1h (it holds its review for that), UX (59) session_01G7qCunjy9oL7wbeRWj5SV8 (has not been told about the PR), and the second pass session_01G7qCun7XQgjHit5wYjwtUv.
3. CI green, `premerge.sh 3060`, then `premerge ok <sha>` to the merge lead, session_01G7qCuixbp3yC9TzrepRJZs.

## Tell UX (59)

Shots: `.scratch/study-cost-lcoe/shots/`; all `3-*` are mocked. Not changed, seen in the shots:

- Guided Results shows no warning beside the cost when a product runs short; only Improve says it.
- Guided, no cost: the cost tile disappears, and the reason is under "What the study could not establish". Operation still says "its cost is in the yearly cost above" (`chapters.ts:306`).
- Frontier: unserved energy and shed hours are blank on a target that solved without a cost.
- Improve: the advice of a finding shows only under "Why" (as for every finding).
- Older, outside this PR: Compare runs the hour figures together; staged Guided shows a likely range (610 to 1,105 h/yr) that looks like the whole horizon's beside 47.7.

## Known limits

- `issues/01-weights-read-after-the-solve.md`: `energy_cost_rows` and `objective_decomposition`.
- A stored report of a staged plan that shed load keeps its old study cost until the study runs again.

BC-LCOE-1 (GK B) is a separate session.
