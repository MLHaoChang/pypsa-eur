Closes findings 08 and 32 of `.scratch/walkthroughs/e2e-2026-12-22/dc-expert` and the FMECA/COPT half of finding 02. The capacity tables of finding 02 are the next PR.

## Changes proposed in this Pull Request

After a study with no dispatch solve, the risk tables and the Monte Carlo run read the live network, where a unit the study built has no size. The FMECA, the COPT and the Monte Carlo run left `genset_new` out, and the workbook's FMEA sheet left out the study's top risk (the site transformer).

- **One reader.** `services/study_solve.py` `read_pair` gives the FMECA, its xlsx, `/results/copt`, `/results/fmea_modes` and the assistant's COPT check one network and the config of the same solve. That is the finished study's own when the live network has no solve, else the live one. The user's own solve always wins. If the study, its report, the sweep or the edit counter moves during the read, the answer is discarded and read again once, then refused (409 `network_busy`).
- **Workbook.** The state `fallback()` returns now carries the study's records, so the FMEA sheet lists the same rows as the FMEA tab, link outages included.
- **Contingency sweep.** GK A's option (a): a sweep run after the study copies the study's network and config, taken from the same `read_pair` answer, so its link outages are measured with the built unit in place. On the data-centre template it now finds what the study found (`grid_import` 0 MWh a year; on the live network it read 118). The record names the solve it measured (`solve_source`). Where another solve is read later (the user's own solve, a new study), the sweep's rows are set aside, never ranked beside that solve's, and the FMEA tab and the workbook say so: "The last check of equipment failures (the contingency sweep) was run on an earlier state of this network, so its rows are left out here. Run it again to include them." The FMECA's sweep column says "Sweep of an earlier state".
- **Monte Carlo run and ELCC candidates** (GK A (68)'s option (a), conditions M1 to M6, verbatim in issue 02). Everything `start_mc` takes from the network or its solve comes from one `read_pair` answer, under the hold it already took: fleet, config, horizon, activity, common-cause groups, maintenance windows, portfolio population, fingerprint and reserve margin. A margin of another solve is not used, and the portfolio block says why. The candidate list reads the same solve, so every asset offered is accepted by the run. With the user's own solve present, the run's result, its answer and the candidate list are byte-identical to master's on two templates.
- **A run of another solve says so.** The record names the solve it measured (`solve_source`), by the same rule as the sweep (`study_solve.solve_match`). When the COPT now shows another solve, `edited_since_study` is true and `GET /results/mc` carries one sentence: "The last Monte Carlo run was made on an earlier state of this network, so its figures cannot be compared with the COPT screening's. Run it again to compare them." The panel shows it in its notice slot, in place of the "edited" line, when a Monte Carlo and a COPT result are both on the page; without a COPT result it reads "The last Monte Carlo run was made on an earlier state of this network. Run it again to refresh it." A run whose fleet leaves out a unit the study built carries the "Left out" line too: the panel shows it when no COPT result does, and the report must say it. The comparison names the row "Sequential MC (earlier state)" and drops the tooltip that says the rows align. A run saved before this PR reads "state not recorded", never a match, with its own sentence: "The last Monte Carlo run does not record which state of this network it was made on, so its figures cannot be compared with the COPT screening's. Run it again to compare them."
- **"Left out" line.** When the network changed after the study, the figures follow the live network and name what they leave out: "Left out: Genset new (36.67 MW). The last study sized it, but the network has changed since. Run the study again to include it." The backend writes the sentence. It shows on the FMECA (Guided and Expert), the COPT chips and the live FMEA rows, once per page, and is also in `fmeca.xlsx` and the report's three reliability chapters. With more than five units the screen opens with a short sentence and "Show all"; files name every unit.
- **Reopened project.** Reopening a project does not load the study's solve, so the COPT and the FMECA read the live network without the built unit. They now say so in the "Left out" place: "The sizes from the last study are no longer loaded, so units it sized may be missing from these figures. Run the study again to include them." The real study test saves, evicts and activates the project.
- **Missing study rows.** When the study's own failure modes are not stored with it, the FMEA tab and the workbook say so instead of showing only generator outages in silence.
- **Expert table height.** On Stress & FMEA in Expert the failure-mode table shrank to no height as soon as the page was longer than the window, so after a study it could not be seen. It was so on master before this PR; the two tables' wrappers now keep their height. The "Expert unchanged" snapshot is updated for that one class (`shrink-0`) and nothing else.
- **Report wording.** The reliability chapters said "Read live from the project's open network" in every case. They now say when the figures come from the study's solve.
- **Maintenance windows.** A window on a unit the network holds without a size was refused as "no longer in the network", which is false. The refusal now gives the reason, in the same words as the common-cause group refusal.

## Readers of the live network under results and adequacy

Readers that go through `_results_run()` already serve the study's solve and are not listed. Lines are at this PR's head.

| Reader | Where | Class |
|---|---|---|
| `get_fmea_modes` | `routers/results.py:1301` | moved here |
| `_fmeca_payload` (`/fmeca`, `fmeca.xlsx`, the report's reliability chapters) | `routers/results.py:1354` | moved here |
| `get_copt` | `routers/results.py:2211` | moved here |
| `source` (assistant's COPT check) | `harness/copt_calculations.py:151` | moved here |
| `_fmea`, `_fmeca` (workbook) | `services/results_workbook/views_adequacy.py` | already on the run; now with the study's records |
| `start_mc` | `services/adequacy/mc_loop_runner.py:58` | moved here |
| `get_mc_elcc_candidates` | `routers/results.py:1984` | moved here |
| `start_fmea_sweep` | `services/adequacy/fmea_sweep_runner.py:35` | moved here |
| `_served_run`, `list_assets` | `routers/asset_results.py:18`, `:36` | no study fallback; dispatch metrics need a fresh solve, so none are shown after a study |
| `get_common_cause`, `put_common_cause`, `get_maintenance`, `put_maintenance` | `routers/results.py:1411`, `1453`, `1509`, `1564` | input editors: checked on the live network, since saving makes the study out of date |
| `_results_run`, `_side_results`, `_solved_settings`, `get_objective_decomposition`, `_headline_cards` | `routers/results.py:403`, `384`, `294`, `591`, `4485` | the run selector, or its answer when there is no run |
| `_ic_current_assumptions`, `post_investment_case` | `routers/results.py:3033`, `3131` | the study's run first, live only without one |
| `_ics_base`, `post_business_case`, `get_eh_readiness` | `routers/results.py:3235`, `3791`, `4250` | model inputs, not run-derived |
| `get_plausibility`, `get_business_case_options`, `_bc_read_solve`, `preview_billing` | `routers/results.py:239`, `3518`, `3701`, `4746` | refuse, or withhold the run's outputs, without a current live solve |
| `get_results_workbook_views`, `get_results_workbook`, `get_energy_flows_csv` | `routers/results.py:3965`, `4109`, `4873` | read guard only; the content comes from `_results_run()` |
| `start_front`, `_apply_rows`, `apply_front_point`, `start_frontier`, `start_margin_loop`, `start_coupling_loop`, `check_eh_study_start` | `services/adequacy/front_runner.py:178`, `290`, `401`, `frontier_loop_runner.py:36`, `margin_loop_runner.py:77`, `coupling_loop_runner.py:145`, `eh_study_runner.py:409` | start a study that sizes the units itself, or write inputs |
| `_edited_since_solve`, `_live_network` | `services/adequacy/grid_readiness.py:3089`, `3477` | the live solve's stamp, and a copy of the inputs |
| `PrivateStudy.network`, `_fill` | `services/adequacy/private_study.py:52`, `services/results_workbook/scenarios.py:162` | a study's private copy; a scenario's own context |

## Who shows Monte Carlo figures beside the COPT's (M4)

| Consumer | Where | Says it |
|---|---|---|
| `GET /results/mc` | `routers/results.py:1905` | yes: `solve_match`, `solve_note` |
| Monte Carlo panel and its comparison table | `frontend/src/pages/results/McPanel.tsx` | yes |
| Assistant, `get_adequacy_results('mc')` | `services/chat_tools.py:4588` | yes, the route's answer |
| Assistant's study report and the report document | `services/adequacy/study_report.py:291`, `services/reports/evidence.py:1499` | yes, a required disclosure, also in the Monte Carlo section's own |
| Run evidence | `services/run_evidence.py` `_study_result` | the route's answer when the run finished |
| Results workbook | none | shows no Monte Carlo figures |
| Loop panels | `LoopPanel.tsx`, `MarginLoopPanel.tsx` | read only the horizon length, from the COPT first |

A stored report's hash ignores the "not recorded" sentence, so a report saved on master for a project without a study stays current.

## Known limits

- **Two solves of the user's own have one name, "live".** A Monte Carlo run or a sweep made before Run LOPF, with no edit and no study, still reads as the solve shown, as on master. Only a study's solve against another is told apart here. Issue 34 of the walkthrough has the numbers and a way to fix it.
- **Reopening a project** does not restore the study's solve (`.scratch/template-e2e/issues/71`). The risk tables say that units may be missing but cannot name them, and the figures are the live network's.
- Editing the network after a sweep of the study's solve sets that sweep's rows aside; before, a sweep's rows stayed on screen with an out-of-date line. A sweep of the live network keeps that behaviour.
- (Issue 33) When no unit is left to screen, `/copt` and `/fmea_modes` still answer 204, with no line.

- (Issue 35) After an edit, a battery the study built is missing from the Monte Carlo run and the "Left out" line does not name it.
- A run's evidence names the solve only when it is a study's, so every other run's evidence keeps master's bytes.

## Size

`pypsa-gui` adds about 2,170 lines: 587 of code and 1,584 of tests and fixtures. That is over the 1,500 of PR-SIZE-1; the coordinator decided on one PR, since the Monte Carlo part must not merge after the rest (GK A).

## Tests

`tests/test_adequacy_reads_study_solve.py` drives the real routes, including a real study on the data-centre template and a real sweep after it, whose link outages equal the study's (red before the sweep read the study's solve). `LeftOutLine.test.tsx` covers the line in each place, Guided and Expert, with nothing left out, and "Show all".

`tests/test_mc_reads_study_solve.py` drives the Monte Carlo part, red first: its fleet equals the COPT's (names, MW, q), except that it samples the import Link where the COPT counts the grid behind it; a study replaced during the read; refusals unchanged; staleness; the report; every candidate accepted. The real study test also runs it.

`mutants.py` on the Monte Carlo part, all against `test_mc_reads_study_solve.py`: 58 mutants, 49 killed, 9 survivors.

| Module | Killed | Survivors, each applied by hand to the test file named |
|---|---|---|
| `mc_loop_runner.py` | 6 of 8 | two on the location gate: killed by `test_live_runner_location_gate.py` |
| `study_solve.py` | 14 of 16 | two, on `solve_match` and `sweep_of_another_solve`: killed by `test_adequacy_reads_study_solve.py` |
| `study_state.py` | 9 of 9 | |
| `campaign.py` | 4 of 5 | one, on a missing record: killed by `test_adequacy_campaign.py` |
| `evidence.py` | 12 of 16 | four: three killed by `test_report_evidence.py`; the fourth, `sections.get('mc') or {}`, is accepted, because `Evidence` always has an `mc` section |
| `study_report.py` | 1 of 1 | |
| `portfolio.py` | 3 of 3 | |
| `routers/results.py` | none | the changed lines give no mutants |

Before the Monte Carlo part, `mutants.py` on the eight modules changed then: 21 survivors. Tests were added and 12 mutants covering most of them were applied again by hand; all 12 were killed. Not rerun: near-duplicate variants on the same lines (`or {}` operands, `held is not None`). Accepted: two on `now < _SHOWN_SIZE <= was` that differ only for a size of exactly 0.005.

`scripts/coord/prepush.sh` ran in full on `e2a22498`. Ruff, `tsc`, the contract steps, the mapped backend tests and the repr guard passed. One mapped frontend test failed: the snapshot named under "Expert table height". The head after it changes only that snapshot and its test's comment; `tsc` and all 13 mapped frontend files pass on it. The random-order step was cut off at 90 minutes with no failure (seed 154653), so CI covers the rest of it.

## Pictures

In `.scratch/walkthroughs/e2e-2026-12-22/dc-expert/shots/left-out/`, light and dark: the FMECA and the COPT after a study, then after an edit with one unit left out and with several. They come from a real study; the "several" pictures swap in a longer unit list. `sweep-set-aside-*` show the FMEA tab when the last sweep was run on an earlier state. `mc-*` show the Monte Carlo panel, from its notice to the comparison table, for a run of the solve shown, for one of an earlier state, and for one with no solve recorded (the last swaps the backend's sentence into a real answer). `shoot.mjs` makes them.

## Checklist

**Required:**
- [x] Changes are tested locally and behave as expected.
- [x] Code and workflow changes are documented.
- [x] A release note is added as a new file under `doc/release-notes.d/` (see its `README.md`); `doc/release_notes.md` is not edited directly.
- [x] The description is human-written and any AI-generated content is marked. (AI-generated, marked below.)

Session: session_01G7qCukWsYXns6oHUwaiGiD

🤖 Generated with [Claude Code](https://claude.com/claude-code)

https://claude.ai/code/session_01G7qCukWsYXns6oHUwaiGiD
