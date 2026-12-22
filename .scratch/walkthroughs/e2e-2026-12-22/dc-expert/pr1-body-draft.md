Closes finding 08 of `.scratch/walkthroughs/e2e-2026-12-22/dc-expert` and the FMECA/COPT half of finding 02. The capacity tables of finding 02 are the next PR.

## Changes proposed in this Pull Request

After a study with no dispatch solve, the risk tables read the live network, where a unit the study built has no size. The FMECA and the COPT left `genset_new` out, and the workbook's FMEA sheet left out the study's top risk (the site transformer).

- **One reader.** `services/study_solve.py` `read_pair` gives the FMECA, its xlsx, `/results/copt`, `/results/fmea_modes` and the assistant's COPT check one network and the config of the same solve. That is the finished study's own when the live network has no solve, else the live one. The user's own solve always wins. If the study, its report, the sweep or the edit counter moves during the read, the answer is discarded and read again once, then refused (409 `network_busy`).
- **Workbook.** The state `fallback()` returns now carries the study's records, so the FMEA sheet lists the same rows as the FMEA tab, link outages included.
- **Contingency sweep.** GK A's option (a): a sweep run after the study copies the study's network and config, taken from the same `read_pair` answer, so its link outages are measured with the built unit in place. On the data-centre template it now finds what the study found (`grid_import` 0 MWh a year; on the live network it read 118). The record names the solve it measured (`solve_source`). Where another solve is read later (the user's own solve, a new study), the sweep's rows are set aside, never ranked beside that solve's, and the FMEA tab and the workbook say so: "The last check of equipment failures (the contingency sweep) was run on an earlier state of this network, so its rows are left out here. Run it again to include them." The FMECA's sweep column says "Sweep of an earlier state".
- **"Left out" line.** When the network changed after the study, the figures follow the live network and name what they leave out: "Left out: Genset new (36.67 MW). The last study sized it, but the network has changed since. Run the study again to include it." The backend writes the sentence. It shows on the FMECA (Guided and Expert), the COPT chips and the live FMEA rows, once per page, and is also in `fmeca.xlsx` and the report's three reliability chapters. With more than five units the screen opens with a short sentence and "Show all"; files name every unit.
- **Missing study rows.** When the study's own failure modes are not stored with it, the FMEA tab and the workbook say so instead of showing only generator outages in silence.
- **Expert table height.** On Stress & FMEA in Expert the failure-mode table shrank to no height as soon as the page was longer than the window, so after a study it could not be seen. It was so on master before this PR; the two tables' wrappers now keep their height.
- **Report wording.** The reliability chapters said "Read live from the project's open network" in every case. They now say when the figures come from the study's solve.
- **Maintenance windows.** A window on a unit the network holds without a size was refused as "no longer in the network", which is false. The refusal now gives the reason, in the same words as the common-cause group refusal.

## Readers of the live network under results and adequacy

Readers that go through `_results_run()` already serve the study's solve and are not listed. Lines are at this PR's head.

| Reader | Where | Class |
|---|---|---|
| `get_fmea_modes` | `routers/results.py:1330` | moved here |
| `_fmeca_payload` (`/fmeca`, `fmeca.xlsx`, the report's reliability chapters) | `routers/results.py:1390` | moved here |
| `get_copt` | `routers/results.py:2226` | moved here |
| `source` (assistant's COPT check) | `harness/copt_calculations.py:157` | moved here |
| `_fmea`, `_fmeca` (workbook) | `services/results_workbook/views_adequacy.py` | already on the run; now with the study's records |
| `start_mc` | `services/adequacy/mc_loop_runner.py:139` | follow-up, issue 32 |
| `get_mc_elcc_candidates` | `routers/results.py:2012` | follow-up, issue 32 |
| `start_fmea_sweep` | `services/adequacy/fmea_sweep_runner.py:85` | moved here |
| `_served_run`, `list_assets` | `routers/asset_results.py:25`, `:38` | no study fallback; dispatch metrics need a fresh solve, so none are shown after a study |
| `get_common_cause`, `put_common_cause`, `get_maintenance`, `put_maintenance` | `routers/results.py:1430`, `1487`, `1539`, `1616` | input editors: checked on the live network, since saving makes the study out of date |
| `_results_run`, `_side_results`, `_solved_settings`, `get_objective_decomposition`, `_headline_cards` | `routers/results.py:412`, `390`, `319`, `615`, `4488` | the run selector, or its answer when there is no run |
| `_ic_current_assumptions`, `post_investment_case` | `routers/results.py:3038`, `3144` | the study's run first, live only without one |
| `_ics_base`, `post_business_case`, `get_eh_readiness` | `routers/results.py:3272`, `3802`, `4294` | model inputs, not run-derived |
| `get_plausibility`, `get_business_case_options`, `_bc_read_solve`, `preview_billing` | `routers/results.py:262`, `3582`, `3722`, `4772` | refuse, or withhold the run's outputs, without a current live solve |
| `get_results_workbook_views`, `get_results_workbook`, `get_energy_flows_csv` | `routers/results.py:3969`, `4129`, `4878` | read guard only; the content comes from `_results_run()` |
| `start_front`, `_apply_rows`, `apply_front_point`, `start_frontier`, `start_margin_loop`, `start_coupling_loop`, `check_eh_study_start` | `services/adequacy/front_runner.py:201`, `337`, `431`, `frontier_loop_runner.py:94`, `margin_loop_runner.py:240`, `coupling_loop_runner.py:290`, `eh_study_runner.py:464` | start a study that sizes the units itself, or write inputs |
| `_edited_since_solve`, `_live_network` | `services/adequacy/grid_readiness.py:3092`, `3499` | the live solve's stamp, and a copy of the inputs |
| `PrivateStudy.network`, `_fill` | `services/adequacy/private_study.py:53`, `services/results_workbook/scenarios.py:176` | a study's private copy; a scenario's own context |

## Known limits

- **Reopening a project** does not restore the study's solve (`.scratch/template-e2e/issues/71`), so the risk tables read the live network and cannot name the unit left out.
- Editing the network after a sweep of the study's solve sets that sweep's rows aside; before, a sweep's rows stayed on screen with an out-of-date line. A sweep of the live network keeps that behaviour.
- (Issue 33) When no unit is left to screen, `/copt` and `/fmea_modes` still answer 204, with no line.

## Tests

`tests/test_adequacy_reads_study_solve.py` drives the real routes, including a real study on the data-centre template and a real sweep after it, whose link outages equal the study's (red before the sweep read the study's solve). `LeftOutLine.test.tsx` covers the line in each place, Guided and Expert, with nothing left out, and "Show all".

`mutants.py` on the eight changed modules (run before the Monte Carlo part): 21 survivors. Tests were added and 12 mutants covering most of them were applied again by hand; all 12 were killed. Not rerun: near-duplicate variants on the same lines (`or {}` operands, `held is not None`). Accepted: two on `now < _SHOWN_SIZE <= was` that differ only for a size of exactly 0.005.

## Pictures

In `.scratch/walkthroughs/e2e-2026-12-22/dc-expert/shots/left-out/`, light and dark: the FMECA and the COPT after a study, then after an edit with one unit left out and with several. They come from a real study; the "several" pictures swap in a longer unit list. `sweep-set-aside-*` show the FMEA tab when the last sweep was run on an earlier state. `shoot.mjs` makes them.

## Checklist

**Required:**
- [x] Changes are tested locally and behave as expected.
- [x] Code and workflow changes are documented.
- [x] A release note is added as a new file under `doc/release-notes.d/` (see its `README.md`); `doc/release_notes.md` is not edited directly.
- [x] The description is human-written and any AI-generated content is marked. (AI-generated, marked below.)

Session: session_01G7qCun9VjnuAnGsUbfdt8T

🤖 Generated with [Claude Code](https://claude.com/claude-code)

https://claude.ai/code/session_01G7qCun9VjnuAnGsUbfdt8T
