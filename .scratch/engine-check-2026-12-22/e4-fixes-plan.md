<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E4-01 to E4-04: agreed plan (GK A2 (6), 22 December 2026)

Order: PR 1 = E4-02 + E4-03 (GO), PR 2 = E4-01 (GO), PR 3 = E4-04 (send the plan again after PR 2).

## Rulings

- A step that is short counts whole. The finder's battery (40 MWh, 12 h without sun) gives 8 h and 80 MWh at 15 min and 1 h, and 9 h and 80 MWh at 3 h. This replaces the finder's "same LOLE at both": one LOLE rule at every step, erring to the safe side.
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

Done in `mc.py` and `mc_zonal.py`: float64 sums, `MCInputs.step_h`, `step_clock`, `clock` on the result, F1's hazards, the step in every dispatch and chain.
`repro/e4/one_hour_digests.py` gives the same four digests on master and here (run with `PYTHONPATH=.` from the backend).
`repro/e4/e4_01_to_04.py`: E4-02 18.8 / 0.4 / 0 h; E4-03 8 h and 9 h, 80 MWh at both.

Tests that pin 32-bit bytes and need a float64 pin: `test_adequacy_rbd` (sample_capacity_is_byte_identical), `test_adequacy_common_cause` (mc_without_groups), `test_adequacy_profiled_units` (M2_scalar), `test_adequacy_mc_pockets_zonal` (b5 golden JSON). For each, first show that master's values differ from the new ones by float32 rounding only; that is not shown yet.

Still to do: the new tests (written after the engine code, against the tests-first rule: break the code to see each fail); F3, F4, F6 to F9; the `clock` on the EH, front and loop payloads and on screen; zonal notes name hub units only, not grid units; the revision stamp; mutants, review, release note, prepush.
