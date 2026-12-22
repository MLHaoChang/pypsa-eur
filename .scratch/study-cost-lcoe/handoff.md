<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Hand-off: study cost and cost per MWh, PR #3060 (2026-12-22, fifth session)

Branch `claude/study-cost-lcoe-1222`, master merged (clean). No OK yet. Everything GK A (69), the second pass and UX (59) asked is built. `definition.md` holds the definition and the owner's decisions.

## Done this session

- **Old saved figures (GK A asks 1 and 2):** new `services/adequacy/old_study_costs.py`, called once in `routers/projects._unwrap_results_state`, which every reader of `results_state.pkl` uses (load, background context, snapshot restore, bundle import, results bundle, Compare). A save writes `cost_basis: 1` in the envelope; a file without it is old. Its docstring states the one rule. Covers `adequacy_report`, both report copies, the redundancy, lever and DtC planning tables, `eh_front`, and the bought-in energy in the sizing section. A staged report that can't tell whether it shed is withheld. Tests: `test_old_study_costs.py` (save, reopen and read each route, old and new; heat; hydrogen without a cost per kg), and one line in `test_study_cost_templates`.
- A single-period cost per MWh stays only if it equals cost ÷ (demand of the ENS target − ENS): the old reader missed a fixed Load beside one with a series.
- **CO2 price with multi-investment off (ask 3):** 80 EUR/t, tested. The loose cap is filed as `issues/02-…`.
- **Two buses short of one product (ask 4):** bus in the finding's id, place in the name ("Hydrogen at p"), which Guided's line reads too.
- **49.12 EUR/MWh** pinned on a real solve (454,915 MWh, as the second pass had it; the prices are mine, chosen to give 49.12).
- **A bug this branch had, not in any review:** the CO2 limit goal (`solver/co2_cap.py`) read the solve's stamp before it was written: its price was NaN on a first staged solve, or on the previous solve's rate. It now reads the weights the network holds. Two tests in `test_dc_co2_cap` failed before and pass now. Say so in the PR body and to GK A.

Ran and passed: `test_old_study_costs`, `test_dc_co2_cap`, `test_report_evidence`, `test_compare_eh_study`, `test_study_cost_basis` in parts (whole file once before the last test edits, which then ran by name), the period and discount tests of `test_adequacy_front`, the template test on eh_datacenter, eh_microgrid, eh_site and eh_microgrid_staged, `tsc`, the two vitest files changed. Not run: the other templates, `prepush.sh`.

## Left

1. Mutants, below. Commit before a run: `mutants.py` refuses a changed file.
2. Shots of an old project: `ONLY="Data centre 2" SHOTS_DIR=<dir> .scratch/study-cost-lcoe/shots-harness/run.sh seed 5-` (about 5 min; the `5-*` part is new and has not run through yet). Look at them, commit the `.small` copies (`scripts/coord/shots.sh`).
3. `prepush.sh`, push, then ask GK A (70) session_01G7qCujuKtYkpsvjzAaDyB6, second pass session_01G7qCun7XQgjHit5wYjwtUv and UX (60) session_01G7qCukjttFaB8nNhbF5H8w for the same head.
4. PR body: `Session:` line (still an older id), Mutants section, drop the "Not in this PR" line about stored staged reports, name what is mocked in the shots. Remove this note and `mutant_shard.py`.
5. All OKs current: `ready for batch <sha>` to Merge lead (3) session_01G7qCuiejXLJ1vjkHp5zzjq (BATCH-TEST-1, no full CI run of your own).

## Mutants (L8)

`python .scratch/study-cost-lcoe/mutant_shard.py <worktree> pypsa-gui/backend/<module> pypsa-gui/backend/tests/<test> <i> <k>` runs every k-th mutant from i in its own git worktree, so shards run side by side. New: `old_study_costs` × `test_old_study_costs` (197 mutants, about 12 s each): 4 run, 4 killed. `co2_cap` × `test_dc_co2_cap`: not run. `levers`: not run. The earlier results:

| Module | Test | Killed | Survived | State |
| --- | --- | --- | --- | --- |
| solve_basis | test_study_cost_basis | 35 | 5 | stopped at 40 of 168, on ebf07a2e |
| front | test_study_cost_basis | 13 | 3 | done, on 9c24f14c |
| eh_review | test_study_cost_basis | 30 | 0 | stopped at 30 of 37, on 9c24f14c |
| levers | test_study_cost_basis | | | not run |
| evidence | test_report_evidence | 6 | 15 | done; run it against test_study_cost_basis, which tests those lines |
| eh_study | test_eh_study_cost_not_established | 6 | 15 | done; that test covers the no-cost path only, so run the survivors against test_study_cost_templates |
| assumptions | test_te2e18_objective_basis | 0 | 1 | stopped at 1 of 3 |

Survivors to argue or test:

- `front.py:456`, two on `years > 0`: equivalent, years are never negative. `front.py:589` `total is None and rep` → `total is None`: not judged.
- `solve_basis.py` (lines of ebf07a2e): 124 finite objective, 126 `captured or {}`, 152 and 237 early return without products, 190 no Loads. 152 and 237 look like shortcuts only; 124 and 190 need a test or an argument.
- `assumptions.py:140` `meta or {}`: not judged.

## Known limits

- Word reports generated earlier (`reports/<id>/v<N>.json`) keep the text and figures they were issued with.
- `issues/01-…` (two readers of restored weights) and `issues/02-…` (loose cap).
- Compare runs the hour figures together (older; UX: file it).
- React warns of two children with one key when the front panel renders the `degenerateRecord` fixture. Not looked into.

BC-LCOE-1 (GK B) is a separate session.
