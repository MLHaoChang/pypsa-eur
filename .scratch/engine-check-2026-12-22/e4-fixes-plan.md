<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E4-01 to E4-04: agreed plan (GK A2 (6), 22 December 2026)

Order: PR 1 = E4-02 + E4-03 (GO), PR 2 = E4-01 (GO), PR 3 = E4-04 (send the plan again after PR 2).

## Rulings

- E4-03, how a short step counts (GK A2 (7), 22 December, after the owner's ACCURACY-FIRST-1; replaces "a short step counts whole"):
  1. Every step 1 h: the whole-hour count stays, bit for bit.
  2. Any other axis: a step counts only for the time after the stores can no longer cover the deficit. A deficit above the stores' power from the start counts the whole step. The finder's case gives 8 h and 80 MWh at 15 min, 1 h and 3 h.
  3. An axis of mixed steps uses rule 2 for all its steps, its 1 h steps included.
  4. Several stores that run empty at different moments: count from the moment the remaining power falls below the deficit. If the dispatch cannot give that moment exactly, use an upper bound and say so.
  5. F4 stays (30 MWh: 9 h, 90 MWh). Add 45 MWh: 7.5 h and 75 MWh at 15 min and 3 h, 8 h and 75 MWh at 1 h. Add a two-store case, checked against the same case at 1-minute steps.
  6. F5's sentence: at 1 h, LOLE counts whole hours; at other steps, the time without supply inside the step. The step length is named when it is not 1 h.
  7. The same rule in `mc_zonal.py`. The PR says which readers take a count of short steps (event count, hours per event, resolution floor, `lole_verdict`) and that each still means what it says.
- Owner rule ACCURACY-FIRST-1: a simplification needs missing data or a measured run time above 24 h as its reason, and is named to the user. PR 2: measure time and memory at and above the table's cap (G2). PR 3: per case without a table proof, why no exact way exists, or its measured time.
- Stored records: do not mark everything. Where the record's network fingerprint matches, spare it only when the network proves it unaffected; any doubt marks it. No fingerprint: mark it.

## PR 1

- F1. `p_repair = min(1, step/MTTR, (1-q)/q)`, `p_fail = p_repair * q/(1-q)`. At 1 h today's numbers bit for bit. The refusal (MTTF under 1 h) stays.
- F2. Step from the index, compared with `snapshot_weightings.stores`; where they differ the result names both. Segmented axes: the weight that must equal the gap is `stores`.
- F3. Test: battery at 3 h steps, MC EENS without outages equals the LP's unserved energy.
- F4. Test: 30 MWh gives 9 h and 90 MWh at 15 min, 1 h and 3 h.
- F5. The result says that LOLE counts whole steps, and the step length, only when a step is not 1 h.
- F6. float64. Test a fleet with solved sizes (`p_nom_opt`) whose remaining units exactly cover the load. If HiGHS sizes trip `SHORTFALL_TOL`, do not raise it here: give GK the numbers.
- F7. List every reader of `_dispatch`, `transition_probs`, `_unit_chain`, `sample_unit_states` with its clock, the RBD cross-check and `dc_backup` included. Check the sizing loop's typical periods: `sizing_loop_runner.reduce_year` multiplies all weight columns, so F2 reports a difference there that is no fault.
- F8. Unaffected by PR 1 = every step 1 h and every sampled capacity (series and profiles included) a whole number of MW. One revision number per PR. Cover every store with a figure (EH report, study record, front; look for exports and the campaign log) and name the ones checked.
- F9. `baseline_key`: two inputs differing only in `step_h` get different keys; without it the key is master's.

## PR 2

- G1. A 1 kW grid does not cure solved sizes: 3 x 33.28471 MW at a load of exactly two units is still split. Merge equal sums exactly, or count a shortfall only above the table's grid error; show it on this fleet against enumeration.
- G2. Where the cap on the table bites, the payload states the step and a bound on the LOLE error.
- G3. COPT and MC agree on every fleet of the test table (MC inside its 95 % range).
- G4. Say what `harness/copt_calculations.py` does afterwards. RTS-79 and RBTS bit-identical.

## PR 3 (plan to be sent again)

- H1. Proof by the table: sound for independent units, and storage charging only from surplus can only lower the LOLE. State it per case; test that it is not offered for common cause, planned outages, pockets, netted units and zonal.
- H2. The proof uses the table after G1, its error bound added on the unsafe side.
- H3. Without a proof, the hours per event must be an upper bound, not a mean.
- H4. Name the statistical method at 1 and 2 events. At most 5 % wrong certificates over 300 seeds; add a fleet with storage and one with a common cause.
- H5. Words: "no shortfall seen, up to X hours possible"; a proven result says it is proven by the table.

## State of PR 1 (second hand-off, 22 December)

Gatekeeper: GK A2 (7), session_01G7qCum1SXEXYRsTHvfB9zh. UX: UX (63), session_01G7qCunPtuR2hUjVecTMxPV. No PR yet, no OKs.

### Built

- The count of a short step: `mc._hours_without_supply` (closed form, exact for the energies `_dispatch` gives), used by `_simulate_blocks`, `_PocketRun` and `mc_zonal`. Whole-hour axes (`step_h is None`) take the old code path. In the two-area engine the hub's and the grid's batteries count together, the grid's through the Link's headroom. Hub and pocket short in one step: the longer time, since both end with the step.
- Hand-calculated tests for one store (8 h, 9 h, 7.5 h and 8 h cases), two stores against 1-minute steps, a mixed axis, efficiency, weights, pockets (single and two-area) and hub plus grid battery. `test_adequacy_mc_step_and_rounding.py` passed as a whole file.
- `corrected_since_study` (with `corrected_since_text`) is its own field, sent only when true; `edited_since_study` is master's again. `study_state.corrected_since`, `corrected_since_field`; `engine_revision.CORRECTED_TEXT`, `corrected_fields`; `frontend/src/utils/correctedStudy.ts`. Readers changed: `/eh_study`, `/eh_front`, the export, the review (chat reads the same), `report_freshness`, FMEA rows, workbook FMEA note and verdict line, front words, grid readiness LOLE row, provenance graph, `run_gates`, project compare; screens: Results card, reliability tile, greeting, RamSummary, SummaryTab, FMEA tab, FrontView, Expert export line (now also shown when no later solve cleared the report).
- Left on edits only, on purpose: what reads the study's own LP solve (`study_solve`, `studyEditedReason`, the Summary's study-solve line), which the correction does not touch; and MC, loop and `front` records, which live in memory only.
- `test_a_weak_grid_study_on_a_network_with_an_import_link_reads_current`: cause found. Its record had no revision number and its Link has outage data, so it was rightly marked as unproven. The fixture stands for a study of today's runner, so it now carries the number; the file passes.
- A1 to A3 are built. A2's second sentence is true: PyPSA's storage balance uses `snapshot_weightings.stores` as the step's hours.

### To send to GK A2 (7) (not sent)

1. Random check, 150 cases of 1 to 3 stores, 12 h, against 1-minute steps (difference in LOLE h, mean / min / max). One store: 3 h and 15 min steps exact. Two stores: 3 h +0.078 / -0.085 / +2.000, 1 h +0.382 / 0 / +0.992, 15 min +0.009 / -0.003 / +0.130. Three stores: 3 h +0.152 / -0.092 / +1.367, 1 h +0.273 / -0.503 / +1.464, 15 min +0.010 / -0.014 / +0.075. EUE differs too, at 3 h by up to +2.8 (two) and +5.9 MWh (three). The cause is the dispatch order, fixed once per step, not the count: the count is exact for the energies given, but NOT an upper bound against finer steps (rule 4). Question: accept, or run steps with two or more stores in shorter parts.
2. Readers of a count of short steps. `resolution_floor_h` is now the worth of one whole short step in one draw; a part step can leave less, so the gates that refuse below it are on the safe side. `event_hours` keeps its floor of one whole step at the heaviest weight, also on the safe side. `lole_verdict` and ELCC only compare hours. No event count or hours per event exists in the engine yet (PR 3). The text "the smallest shortfall it can show" in `eh_review` is strictly true only for whole steps.

### UX (63)'s changes, 22 December 11:24 UTC (not built; they replace the proposed A1 below)

- A1, equal steps: "The time steps are 3 h long. Within a step, only the time without supply counts as lost load." Steps of different length: "The time steps are up to 3 h long. Within a step, only the time without supply counts as lost load." Only when rule 4's upper bound was really used: "Where several batteries run empty at different moments, that time is an upper limit." (The count as built is not an upper bound, so this line waits for GK's ruling.) Send A1 to GK too. No line when every step is 1 h.
- A2: not where the weights differ by design, such as the sizing loop's typical periods. Elsewhere it stands; its second sentence is checked for the LP (see Built). The code still shows it at every difference.
- Stored MC and loop results: that sentence and its tests are dropped; say so in the PR body.
- "Any doubt marks it" is fine with B1. A study with an import Link must not show the banner without cause; cause of the failing test: see Built. A real study from before the correction with an import Link that has outage data still shows it, since its network cannot prove it unaffected.
- RELIABILITY-NETWORK-1's line comes above ours.

### To send to UX (63) (not sent)

- New A1, for the new count: "The time steps are 3 h long. When a battery runs empty during a step, only the time after that counts as lost load."
- B1 has one form only: no stage chooses the design from the Monte Carlo, and the front of an energy-hub study cannot be applied. The words for stored MC and loop results are not needed: those records are not kept on disk.
- Both true: the correction is shown, one line. FMEA rows are marked as well, although PR 1 does not move them (class A follows with PR 2): keep or drop.

### To do

1. `test_eh_study_edited_since.py` and `test_lc40b_reader_stale.py` ran into a time limit of about 110 s without a failure shown: run them in the background. `test_reliability_engine_revision.py`, `test_provenance_graph_eh_study.py`, the nine changed vitest files and the type check pass.
2. Tests still missing: the `clock` field on front, both loops, certification and evidence; `compare`, `run_gates`, `_workbook_verdict` and the workbook note with a corrected study.
3. Benchmarks, ELCC, loop, energy-hub and root adequacy tests on the final code: `scripts/coord/affected-tests.py` from a separate worktree. `affected-tests.txt` in this branch is from the older code.
4. Break-the-code checks, `mutants.py`, mp-code-review, release note, shots (.small.png: MC panel with A1 and A3, Expert, light; certification block with A1; Guided Results with B1 and the tile, light and dark; Expert study panel with B2), prepush, PR.

### Earlier findings that stay

- The four 32-bit pins are rounding alone. With only the float32 accumulators back, all four pass on master's pins. `test_adequacy_rbd`, `test_adequacy_common_cause`, `test_adequacy_profiled_units`: values equal, dtype differs. `b5` golden: LOLE equal, per-draw EUE within 1.7e-5 MWh, trace sums within 6.1e-5. `repro/e4/pinned_cases_dump.py` writes the arrays.
- F6: `repro/e4/highs_sizes.py`, 58 random solves: worst shortfall 0.0 MW, no run with LOLE. `SHORTFALL_TOL` stays.
- F7: other readers of the chains: `rbd.py`, `common_cause.py` (own 1 h clock), `eh_stages.py`, `eh_study.py`, `mc_loop_runner.py` (refusal check only). `dc_backup.py` none. `reduce_year`'s network is not sampled by any MC caller found.
- F8: only `eh_study_record` is kept on disk, with `eh_reference_design_report` and `eh_front` beside it. Not checked: saved report documents, workbook files, decision studies, run evidence, project snapshots beyond the same pickle.
