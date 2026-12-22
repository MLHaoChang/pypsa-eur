<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E4-01 to E4-04: agreed plan (GK A2 (6), 22 December 2026)

Order: PR 1 = E4-02 + E4-03 (GO), PR 2 = E4-01 (GO), PR 3 = E4-04 (send the plan again after PR 2).

## Rulings

- E4-03, how a short step counts (GK A2 (7), 22 December, after the owner's ACCURACY-FIRST-1; replaces "a short step counts whole"):
  1. Every step 1 h: the whole-hour count stays, bit for bit.
  2. Any other axis: a step counts only for the time after the stores can no longer cover the deficit. A deficit above the stores' power from the start counts the whole step. The finder's case gives 8 h and 80 MWh at 15 min, 1 h and 3 h.
  3. An axis of mixed steps uses rule 2 for all its steps, its 1 h steps included.
  4. (Superseded, see "Built": now exact.) Several stores that run empty at different moments: count from the moment the remaining power falls below the deficit. If the dispatch cannot give that moment exactly, use an upper bound and say so.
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

### Built (GO of GK A2 (14), 22 December)

- `copt.FleetTables`: whole-MW fleets keep the 1 MW table bit for bit. Any other fleet gets the sums its units can reach (`SumTable`), no unit split. Sums within 1e-9 MW are one, a group is never wider; a load is covered within 1e-6 MW, as in the Monte Carlo.
- Past `MAX_SUMS` (500,000 for one screening, shared by its periods and event states) every unit is rounded down in one table and up in the other. The true LOLE and EUE lie between. The higher value is shown, the range travels with it, and a row says when its place in the list is open.
- Measured (`repro/e4/table_cap.py`, one year, every size different): 18 units 0.3 s and exact; 40 units 2.5 s, 178 MB, LOLE 302.95 to 303.60 h; 100 units 7.7 s, 189 MB, 190.58 to 192.32 h; 40 units in three periods 3.0 s, 83 MB. A cap of 4,000,000 gave 40 units 303.17 to 303.42 h for 8.2 s and 479 MB.
- Two areas: where the grid's own sizes had to be rounded, the hub is screened twice, with the least and with the most the grid can spare (rounded down and up), and the range runs from the better to the worse. `import_exact` then reads "at most".
- GK A2 (14)'s step from 500,000 to 4,000,000 sums when a goal lies between the two ends: no decision reads a screening figure yet (the certificate reads the Monte Carlo). It comes with PR 3's proof by the table, the first reader; if the goal still lies between, the answer is "not decided".
- `harness/copt_calculations.py` is unchanged: it takes `delta_mw == 1.0` only, and other fleets now send None or the step.
- `ENGINE_REVISION` 3 marks an older study's generator outage rows alone (`outage_rows_outdated`); the verdict keeps revision 2's rule.

## PR 3 (plan to be sent again)

- H1. Proof by the table: sound for independent units, and storage charging only from surplus can only lower the LOLE. State it per case; test that it is not offered for common cause, planned outages, pockets, netted units and zonal.
- H2. The proof uses the table after G1, its error bound added on the unsafe side.
- H3. Without a proof, the hours per event must be an upper bound, not a mean.
- H4. Name the statistical method at 1 and 2 events. At most 5 % wrong certificates over 300 seeds; add a fleet with storage and one with a common cause.
- H6 (GK A2 (9), 22 December). With few shortfall draws the 95 % range (mean +- 1.96 standard errors) is too narrow: two units, known answer, 300 seeds, about 11 draws with a shortfall, and the true value lay above it in 8 to 11 % of runs instead of 2.5 %. The gamma interval for weighted sums (Fay and Feuer 1997) gave 3.0 to 3.7 %. The plan says whether the certificate's "confident" has the same weakness, with a coverage test over 300 seeds.
- H5. Words: "no shortfall seen, up to X hours possible"; a proven result says it is proven by the table.

## State of PR 1 (third session, 22 December)

Gatekeeper: GK A2 (9), session_01G7qCukdbN2Nh6x9EkoRnRp. UX: UX (64), session_01G7qCuiSTqehPvM8WzCxDBb.

### Built

- Rule 4, exactly: on an axis that is not whole-hour the dispatch is followed inside each step from change to change (`mc._fullest_first`, `_next_change`, `_follow_step`), in the single-bus engine, the pockets and `mc_zonal`. Every power is constant between two changes: a store empty or full, or two stores at one level. Stores at one level share so that they stay level: the limit of "fullest first" for ever shorter steps. No upper bound is needed. It replaces the closed form that kept the order fixed for a whole step (off by up to 2.0 h over 12 h with two stores).
- Checked against the unchanged whole-hour code path on short parts (`repro/e4/step_followed_vs_short_parts.py`), 25 random cases each, one to four stores, a pocket, two areas: the worst difference is 0.02 to 0.04 h at 60 s parts and 0.003 to 0.007 h at 10 s parts, so it is the parts' error. A year of 3 h steps with 500 draws takes about 1.1 s with four stores, against 0.6 s for as many 1 h steps.
- A 1 h axis keeps the old code path bit for bit; there the order is still fixed per hour and an hour counts whole (rules 1 and 6).
- `corrected_since_study` (with `corrected_since_text`) is its own field, sent only when true; `edited_since_study` is master's. Readers: `/eh_study`, `/eh_front`, the export, the review, `report_freshness`, workbook verdict line, front words, grid readiness LOLE row, provenance graph, `run_gates`, project compare, and the screens.
- Not marked in PR 1: the FMEA rows (UX (64): their figures do not change; PR 2 marks the generator outage rows). Left on edits only: what reads the study's own LP solve. MC, loop and `front` records live in memory only.

### UX's words (UX (63), 22 December, confirmed by UX (64))

- A1, equal steps: "The time steps are 3 h long. Within a step, only the time without supply counts as lost load." Different lengths: "The time steps are up to 3 h long. ..." No line when every step is 1 h. The upper-limit line is not needed: no upper bound is used.
- A2 (solve and Monte Carlo count a step differently): not on the sizing loop's typical periods. Those networks (`reduce_year`) never reach a Monte Carlo, so nothing shows it there.
- Stored MC and loop results: no sentence, they are not kept on disk.
- RELIABILITY-NETWORK-1's line comes above ours.

### Readers of a count of short steps (rule 7)

`resolution_floor_h` is the worth of one whole short step in one draw; a part step can leave less, so the gates that refuse below it are on the safe side. `event_hours` keeps its floor of one whole step at the heaviest weight, also safe. `lole_verdict` and ELCC only compare hours. No event count or hours per event exists yet (PR 3). "The smallest shortfall it can show" in `eh_review` is strictly true only for whole steps.

### The concentrator's 151 h and 293 h (site-types table)

Not E4-03 and no engine fault: its steps are 1 h. The figures are totals over the horizon (`time_basis: hours_per_horizon`), and the one-period build stands for 18 years. 293 h / 18 = 16.3 h/yr, against 17.5 expected (`repro/e4/concentrator_one_period.py`).

### Done after the first review round (all in the last commit)

- mp-code-review ran on 9667e049. Fixed: a study with any Link is no longer spared (an import without outage data was summed in 32 bit by the two-area engine too); a study is spared only while the open network's fingerprint is the study's (`study_state._inputs_moved`; without a fingerprint it is marked); a long last segment after equal gaps; the empty and full tolerance is each store's own; the period split is reused; the LOLE row says "Out of date", not "Stale"; the provenance graph decides inside its one read.
- Kept, with reasons for the PR body: the edited and corrected marks stay two values (UX asked for two causes); the `step_h` keyword is passed only when set because a test stand-in lacks it; the engine writes the step note's sentences, in UX's words; the review's "repair shorter than a step" sentence is UX's A3.
- To judge: `provenance_graph.eh_study.read` holds the mutation lock, so the fingerprint reads "write in flight" there and the network alone decides.
- One-snapshot blocks run as 1 h steps whatever their weight; the difference is named.
- F8 stays partial: saved report documents, workbook files, decision studies, run evidence and snapshots beyond the same pickle were not checked. Say so in the PR.

Passed on this code: test_adequacy_mc_step_and_rounding, test_reliability_engine_revision, test_provenance_graph_eh_study, test_eh_study_edited_since (without a time limit). On the commit before the last: test_energy_hub_certify, the two loops' new step-note tests. The changed vitest files and tsc finished on the first commit of this session.

### GO conditions of GK A2 (8) and (9), met (fourth session)

- 120 random cases (seeds 0 to 29 of two stores, three stores, pocket, two areas; four 3 h steps each) against the whole-hour path on short parts. Largest difference: 0.021 h and 0.081 MWh at 60 s parts, 0.0034 h and 0.019 MWh at 10 s parts.
- `MAX_CHANGES` = 1,000 changes in one step stop the run with an error (own test).
- The mutant that keeps the order of the step's start fails five tests.
- `repro/e4/time_and_memory.py`, a 3 h year with three stores: 500 draws 1.2 s CPU and 24 MB, 2,000 draws 2.7 s and 95 MB; the same steps taken as 1 h: 0.5 s and 1.3 s, same memory.
- "The smallest shortfall it can show" stays on 1 h steps; on others the headline, the review and the "Next" line name one full time step without supply. The refusal before a study says it so on every axis.

### Left

1. The 426-file affected run and the mutants on the final code; their results go into the PR body.
2. The PR's reviews: GK A2 (10), UX (65), second pass (13).
3. Tell the site-types work about the concentrator (above); its author session is closed.

### Earlier findings that stay

- The four 32-bit pins are rounding alone. With only the float32 accumulators back, all four pass on master's pins. `test_adequacy_rbd`, `test_adequacy_common_cause`, `test_adequacy_profiled_units`: values equal, dtype differs. `b5` golden: LOLE equal, per-draw EUE within 1.7e-5 MWh, trace sums within 6.1e-5. `repro/e4/pinned_cases_dump.py` writes the arrays.
- F6: `repro/e4/highs_sizes.py`, 58 random solves: worst shortfall 0.0 MW, no run with LOLE. `SHORTFALL_TOL` stays.
- F7: other readers of the chains: `rbd.py`, `common_cause.py` (own 1 h clock), `eh_stages.py`, `eh_study.py`, `mc_loop_runner.py` (refusal check only). `dc_backup.py` none. `reduce_year`'s network is not sampled by any MC caller found.
- F8: only `eh_study_record` is kept on disk, with `eh_reference_design_report` and `eh_front` beside it. Not checked: saved report documents, workbook files, decision studies, run evidence, project snapshots beyond the same pickle.

## PR 3, second plan (22 December; to GK A2 (14), words to UX before building)

**Is the certificate's range too narrow (H6)? Yes.** `repro/e4/upper_end_coverage.py`: 300 runs of 500 draws, one week of weight 52.14, repairs of 50 h. Share of runs whose upper end lies below the true LOLE (2.5 % allowed):

| Fleet | True h/yr | Draws with a shortfall | Today | Gamma | Gamma, one event at least h* |
|---|---|---|---|---|---|
| 1 of 2, q 1.85 % | 2.79 | 1.3 | 41 % | 36 % | 0 % |
| 2 of 3, q 1.07 % | 2.94 | 1.2 | 42 % | 38 % | 0 % |
| 1 of 2, q 5 %, battery 8 h | 15.7 | 6.8 | 16 % | 7 % | 0 % |
| 1 of 2, q 5 %, battery 40 h | 3.8 | 1.7 | 35 % | 26 % | 0 % |
| 2 of 3 by day, battery 12 h | 18.6 | 7.6 | 14 % | 5 % | 0 % |
| 1 of 2, q 0.5 %, shared event | 8.8 | 2.2 | 28 % | 21 % | 0 % |

1. **Upper end.** Fay and Feuer (1997) for weighted sums, with one more event of `w = max(heaviest draw, h*) / n`. No draw with a shortfall gives `3.69 h* / n`, never 0.
2. **h\* (H3, an upper bound and not a mean).** A store can only take shortfall away, so a draw loses at most its hours without the stores. h* is the mean of those hours over the worst `3.69/n` share of draws that have any. It comes from draws without the stores, which need no dispatch, and holds for common causes, pockets and two areas alike, since it uses the same sampler.
3. **Proof by the table (H1, H2).** Independent units, one area, no pocket, no netted unit, no planned outage: the outage table's LOLE without stores is an upper bound of the true one. If its higher end (past the table's cap) is within the goal, the result is proven, with no draws needed. Refused in every other case, each with a test.
4. **Convergence.** A run without a shortfall is not converged; it draws on to the limit.
5. **Verdicts.** `certification_verdict` keeps its rule on the new upper end. `lole_verdict` has a second way to pass, "one more draw like the heaviest would still meet the goal". It passes on less than 95 % certainty, so it would go.
6. **Price.** The range gets wider. At 500 draws the mean upper end of the first fleet moves from 7.7 to 16 h/yr. A goal of 3 h/yr with h* = 900 h needs about 1,100 draws without any shortfall; the limit is 2,000.
7. **Test.** The table above, 300 seeds each: at most 5 % wrong certificates.

## PR 3, as agreed (GK A2 (14) GO, 22 December 17:08Z; replaces points 1 to 4 above)

`z` is a draw's hours short without batteries, `x` with them, on the same outages. A battery can only take shortfall away, so `x <= z` in every draw.

1. **Table form**, wherever a table is valid: upper end = LOLE without batteries from the table (its higher end when rounded) − the lower end of the mean of `z − x`. An event no draw shows stays in the figure in full. That lower end is Fay and Feuer's: tested, not proven for general values.
2. **Split form**, everywhere else (two areas, must-stay-on pockets, a fleet the table cannot hold): GK's split at a limit `c`, from 100,000 further draws without batteries. It cannot fall below about `4.4 × the period / 100,000`, 0.38 h on a year.
3. The form is chosen by the table's validity alone, before a figure is seen. Never the smaller of the two.
4. The draws' mean without batteries is held against the table's in every run. More than 4 standard errors apart (for a rounded table: outside its two ends by more than that) gives no upper end, with the reason. One test for each input both must read: import, common-cause event, shared feeder, step length and weight, several periods, maintenance.
5. Energy and every shown period get the same treatment. The lower end keeps its own method. The line for rare outages is replaced wherever either form gives the upper end.
6. A run without a shortfall is not converged: it draws on until the goal is decided or a measured limit is reached. The limit of 2,000 draws is raised, with time and memory measured. The table may go to 4,000,000 sums when the goal lies between its two ends.
7. Coverage with the real engine, 300 seeds, at most 13 too low on each side: the six fleets, the three mixes, one rare long outage, a rare unit never drawn, and cases A and B, in both forms.
8. ELCC's replays read only the mean, so they skip the second run.
9. "One more draw like the heaviest would still meet the goal" as a way to pass goes to the owner, in its own commit, with all nine templates and run profiles before and after.

Checked on made-up distributions (`repro/e4/split_check.py`, `table_check.py`; 300 repeats, 13 may be too low): split 0; table form at most 10.
