<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Hand-off: critical-load availability per investment period (issue 04)

Branch `claude/staged-critical-load-availability`, no PR yet. Plan verdict (GO, rulings A-C, conditions S1-S10): `## Comments` of `.scratch/gridspine-coherence-2026-12-22/issues/04-*.md`.

## Built (slice 1: engine, mix, RAM, DC 32)

- `services/adequacy/rbd.py`: `_PeriodView`, `template_rbd(period=)`, `period_rbds`, `undrawn_generators`, `refuse_all_periods`. `template_rbd(n)` without a period stays a catalogue of names and rates.
- `services/adequacy/activity.py`: `period_capacities` (vintages on units, links and lines).
- `services/adequacy/ram_exchange.py`: `constraints_out_by_period`, `by_period`, `_period_floor`.
- `services/study_chain/`: `availability.period_metric`, `worst_period`; `mix._availability`; `bundle_chain._run_ram`; `record` (`by_period`, `ALL_PERIODS_CODE`, `evaluate(staged=)`); `NetworkProbe.staged`; `feedback_template.ram`.
- Readers: `option_ranking.mix_figures` (old figure not shown), `reports/chapters.py`, `routers/reports.py`, `frontend/.../stageChain.tsx` (one clause of wording: needs UX 59, session_01G7qCunjy9oL7wbeRWj5SV8).
- Tests: `test_adequacy_rbd_periods.py`, `test_scenario_bundle_ram_periods.py`, `fixtures/flat_availability_pins.json` (recorded on master). Three existing test stubs of `template_rbd` now accept keywords.

## Checks so far

- Pass on the handed-off tree: `test_adequacy_rbd`, `_bop`, `_activity`, `test_ram_exchange`, `test_study_chain_availability`, `test_chain_feedback_template_wiring`, `test_scenario_bundle_chain -k "dc17 or ram or floor"`, vitest `StudyChainStepper` (29).
- Pass before the last small edits or a reformat: the two new test files, `test_report_bess_ram_record`, `test_chain_feedback_template`, `test_chain_feedback`, mix, mix_ranking, stage_limits.
- Not run: the rest of `test_scenario_bundle_chain.py`, `test_report_ram.py` on this tree, `tsc`, mutants, mp-code-review, prepush.

## Left for slice 1

1. Run what is listed as not run or run earlier, above.
2. Mutants on rbd, activity, ram_exchange, availability, record, mix, bundle_chain, feedback_template, option_ranking. S9 names five that must die: wrong period's snapshots, activity mask dropped for one class, best instead of worst, refused period skipped, schedule cap dropped.
3. `mp-code-review`, prepush, PR (body: table below, S1-S10), GK A (68) session_01G7qCujgWwziEJA7eXPLJ1h (replaces 67; the plan GO stands), UX 59, `review <pr>: second pass` to the coordinator, then `premerge ok <sha>` to the merge lead session_01G7qCumuWMef6M2NmvCC2mN.

## Before and after (h/yr without supply), for the PR body (S10)

| Case | Before | After (headline) | Every period |
|---|---|---|---|
| eh_datacenter_staged | 48.29 | 48.29 (2035) | 46.27, 46.36, 48.29 |
| modified data centre | 121.7 | 325.4 (2035) | 46.3, 62.0, 325.4 |
| eh_microgrid_staged | 92.05 | 92.05 (2027) | 92.05 in each |
| eh_ammonia_staged | 8760 | 8760 (2027) | 8760 in each |
| eh_concentrator_staged | 8760 | 8760 (2027) | 8760 in each |
| eh_h2_hub_staged | refused (two source buses) | refused, naming the periods | none |

S1: the 15 MW energized in 2027 does not move 46.3, because the critical peak needs 12.5 MW.

## Slice 2: FMECA and its readers (not started)

`build_fmeca_payload` still uses the all-periods diagram, so on a staged project the FMECA figure differs from the mix figure until slice 2 lands. To do: worst period with common cause included, `period`/`periods` with each period's spofs, `truncated`, `capped` (B); groups with under two members in service named and not applied (S8); windows likewise; flat payload pinned (S3); fmeca.xlsx, workbook note, report chapter, `get_fmeca` description. Then the FMECA and RBD panels (UX).

## Neighbours

- DC 27 (session_01G7qCujE8TPWvSd1QPCeqDo): `contingency_dispatch.py` stays untouched; `common_cause_rates` reads the catalogue.
- DC 32 (session_01G7qCuiYGaTgTXibk6zMpHS, PR #3059): asked this branch to change `feedback_template.ram()`; done. It holds `feedback_run.py`, `feedback_store.py`, `routers/study_chain.py`.

## Follow-ups to file

- A flat network's import ignores the energization schedule (S1).
- `activity._CLASS_OF_COMP` has no Link, so the Monte Carlo counts a split battery's vintaged charger and discharger in every period.
- A RAM record *skipped* before this change is not marked out of date: it holds no figure.
