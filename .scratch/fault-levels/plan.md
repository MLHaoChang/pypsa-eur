# Fault level faults: plan

Findings: branch `claude/engine-check-e2-loadflow`, `.scratch/engine-check-2026-12-22/issues/` e2-13, e2-07, e2-06, e2-08.

## PR 1: E2-13, one solve with every source

The relay check worked out each genset alone and added the currents; a converter's whole current counted at the fault. Both are too high.

1. Bus minimum: `island_sc._island_min` takes `island_sc_seq.solve_fault(..., "3ph")` at each bus. The maximum stays.
2. Relay (`island_sc_seq.relay_fault`), two parts added as phasors:
   - gensets: each one's own terminal current from the solve with all gensets and no converter, times mu or lambda (`min(1, lambda / x)`), then carried by the network;
   - converters: through the network with the gensets passive in it, no decay.
3. Conditions of GK GridSpine (22 December):
   1. x is the machine's current at its own bus over its rated current.
   2. The net cache tells apart the current limit, `gfl_min_case` and the set of sources.
   3. The converters' phases are those of `solve_fault`; without decay the result is that solve, also with a tap and a bypassed series capacitor.
   4. What cannot be calculated reads "not calculated" with its reason, never "blind" and never 0.
   5. A current away from the fault is not "sees the fault"; a direction that is not judged is named.
   6. The detail sentences and `bypass_ka` hold for a sum of phasors; no negative bypass.
   7. With #3124 (running gensets): the campus handed over carries the running units' rating, and x''d is per unit of it. Whoever lands second tests both together (8 x 1.25 MW, one running, fault at MV1: about 0.135 kA).
   8. Before and after for the nine templates, with each changed figure and verdict of the island's grid strength.
4. Stored studies made the old way are marked as out of date (`island_sc.FAULT_RULE`).

## PR 2: E2-07 and E2-08 (not merged before the owner's answer)

End temperature from the fault itself, 90 °C start, at most 250 °C.

- A relay under test: its own operating time plus the breaker's. A relay that turns out blind does not clear, so its cable takes 250 °C.
- Start the repeated solve at 250 °C; if it does not settle, keep 250 °C and say so. Only cables that carry fault current heat up; the others stay at 90 °C.
- An overhead line is not an XLPE cable: its own limit and constant, or named as not covered.
- Grid strength, flicker and voltage dips describe normal operation: they take the minimum with cables at 90 °C. Relays take the end-of-fault figure. List every reader of `ikss_min_ka`.
- E2-08: one shared voltage factor. Exactly 1 kV is low voltage, also on the pandapower route. The edition is named as "not verified".

## PR 3: E2-06

- **MOTOR-RANGE-1** (owner): judge both ends, the stated motors alone and the whole load as motors. Fail if the low end fails, pass only if the high end passes, else "not decided".
- **MOTOR-RANGE-2** (owner): IT load behind a stated UPS with electronics is left out of the high end and named. IT load without a stated UPS, cooling and offices count.
- `motors_total_kw` states all motors of a load (0: none); then both ends are the same.

- Motors with `motor_kw` and `start_method` count in the maximum and the peak, always, not in the minimum.
- A soft-started motor counts with the motor's own start current, not the starter's limit.
- A drive counts 0 only if it cannot feed back; not stated counts 0 at the low end and as feeding back at the high end.
- `motor_kw` may describe only the largest motor of a load; the rest stays "not stated".
- A load without motor data is named beside the switchgear verdict.
