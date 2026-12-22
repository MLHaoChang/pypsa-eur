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

## State of PR 1

Gatekeeper: GK A2 (7), session_01G7qCum1SXEXYRsTHvfB9zh. UX: UX (63).

Engine, done: float64 sums, `MCInputs.step_h`, `step_clock`, F1's hazards, the step in every dispatch and chain, `baseline_key` (F9), `clock` on the MC, EH certification, front and both loop payloads, grid units, events and feeders named in the step note.
**Engine, not done: the new count above.** The code still counts a short step whole (`mc.py` `_simulate_blocks` and `_dispatch`, `mc_zonal.py`), and `test_adequacy_mc_step_and_rounding.py` still expects 9 h for 40 MWh at 3 h.

The four 32-bit pins, shown to be rounding alone:
- With only the float32 accumulators put back into the new code (five casts in `mc.py`, one in `mc_zonal.py`), all four tests pass on master's pins.
- `test_adequacy_rbd`, `test_adequacy_common_cause`, `test_adequacy_profiled_units`: every value equals master's exactly, only the dtype differs. Master's digests are kept, taken on the values as float32, with a check that the cast loses nothing.
- `b5` golden: every LOLE figure is equal; per-draw EUE moves by at most 1.7e-5 MWh, the trace sums by at most 6.1e-5. The JSON is written again.
- `repro/e4/pinned_cases_dump.py` writes the arrays; run it on both trees and compare.

F6: `repro/e4/highs_sizes.py`, 58 random least-cost solves (29 simplex, 29 IPM, no storage): worst shortfall 0.0 MW, no run with LOLE. `SHORTFALL_TOL` stays.
F7: other readers of the chains. `rbd.py`, `common_cause.py` (closed forms and RBD sampling on their own 1 h clock), `eh_stages.py`, `eh_study.py`, `mc_loop_runner.py` (the refusal check only). `dc_backup.py` uses none. `reduce_year`'s network is not sampled by any MC caller found.
F8: `services/adequacy/engine_revision.py`. Only the EH study record is kept on disk (`eh_study_record`, with `eh_reference_design_report` and `eh_front` read beside it); MC, loop, frontier and front records and the campaign log live in memory. Not checked: saved report documents, workbook files, decision studies, run evidence, project snapshots beyond the same pickle.

UX (63)'s verdict, 22 December, not built yet (the screen has the words first proposed):
- A1: "The time steps are 3 h long, so a step with any shortfall counts as 3 hours of lost load." This was written for the old count and needs new words for rule 6 above, agreed by GK A2 (7) and UX.
- A2: "Batteries and repairs run in steps of 1 h here. The solve counted each step as 52 h for the batteries, so the two can differ." UX asks to check that the second sentence is true for the LP.
- A3: "Repairs of “gen-1” and “gen-2” are shorter than the 3 h step. Each of their outages lasts at least one step here, and their total outage time is unchanged." One unit: "The repair of “gen-1” is shorter than the 3 h step. Each of its outages lasts at least one step here, and its total outage time is unchanged." Five names, then "and N more".
- B1: "An app update corrected the reliability calculation after this study ran, so its verdict and expected shortfall may be wrong. Run the study again to refresh." If the design was chosen from these figures: "so its verdict, its expected shortfall and the design chosen from them may be wrong".
- B2: "Out of date: an app update corrected the reliability calculation after the study ran. Run the study again for a current export. The JSON file notes this too." Only if the JSON carries the cause.
- B3: "An app update corrected the reliability calculation after the study ran. Run the study again to refresh."
- B4: "An app update corrected the reliability calculation after the last study ran. Run the study again in Hub design."
- The cause is its own field; `edited_since_study` must NOT read true for a correction. The code does the opposite today (`study_state.edited_since` returns True), so the gates that refuse on it need the new field as well.
- Every reader shows the right cause, or only "out of date": `EditedSinceStudyBanner`, `studyEditedReason` in `NotSolved.tsx`, `FrontView`, `RamSummary`, the FMEA source words, the Summary, `grid_readiness.py`, `views_adequacy.py`, the assistant's answers. Both true: show the correction, one line.
- Stored MC and loop results: "An app update corrected the reliability calculation after this run, so its figures may be wrong. Run it again to refresh." A stored front: the same with "this study".
- Tests: one per cause, both together, a study proved unaffected, one parity test of the sentence across UI, chat and export.
- Shots (.small.png): MC panel with A1 and A3 (Expert, light); certification block with A1; Guided Results with B1 and the tile (light and dark); Expert study panel with B2.

Tests: `affected-tests.txt` was taken while files were being edited. Of its 6 FAIL lines, the 3 pin files pass after their change (not run again as whole files), `test_lc06_d12_zonal_mc` passes on a rerun, `test_provenance_graph_eh_study::test_a_weak_grid_study_on_a_network_with_an_import_link_reads_current` still fails (a study with an import Link now reads stale; cause not looked at), and `test_lc40b_reader_stale` ran into a 110 s limit without a result. The benchmark, ELCC, loop, energy-hub and root adequacy tests need a run on the final code.

Still to do: the above; new tests broken on purpose one by one; tests for the front, loop, certification, evidence and export fields and for `StepClockNote`; mutants; mp-code-review; release note; prepush; the PR.
Overlap: RELIABILITY-NETWORK-1 wording (session_01G7qCunHm4bn8jtdip7svue, branch claude/reliability-network-wording) proposes to go first; it adds a field at the end of `MCInputs` and one key to the same result dicts.
