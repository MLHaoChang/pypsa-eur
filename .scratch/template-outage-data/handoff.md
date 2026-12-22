<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Hand-off: sourced failure data in the templates (OUTAGE-DATA-1 to -3)

Written 22 December 2026, about 13:30Z. **PR 1 is #3101**, branch `claude/sourced-outage-data`, base master 05ac647b. The gatekeeper's conditions O1 to O9 in full are in this file at commit 968a46a4.

## State of PR 1 (#3101)

- Review done (standards and spec); findings fixed. `prepush.sh` passed before the last test-only commits; its mapped backend step was cut at 600 s, its random-order step was left out and is still to run.
- Mutants: `bop.py` 28 of 28 killed, `data_gaps.py` 12 of 13 and `flow_service.py` 5 of 6; both survivors have a test now.
- Test files: `.scratch/claude-sourced-outage-data/affected-tests.txt`. **`affected-tests.py` misses files**: tests that hold a recorded digest of a template are not all in its list. To find them, search `tests/` for hex digests together with a template's name. CI covers them too.
- Digest tests keep their digest and put the old failure data back first: `tests/_outage_data_before.py`, `tests/_fmeca_master_pin.py`. Use the same for any further one.
- CI: Guards failed once (a file not formatted), fixed. Run the pinned ruff's `format --check` on every changed test file before a push.

## Reviews

| Who | Session | State |
|---|---|---|
| GK A2 (13) | id from the coordinator; (12) was session_01G7qCunKsZWuLXi6atkwAr8 | (12) read the engine, template and test code at ec9018dc: no fault, no verdict. Its two questions (microgrid diagram, narrow range at 2,000 draws) are answered in the PR body. Wants the final head |
| UX (66) | session_01G7qCuo5vSsVxFTLKPHe9qg | labels OK; has the crops and three wording changes; no verdict on a head yet; waits for the PR 3 design |
| Second pass | id from the coordinator; (15) handed off | send the final head when the gatekeeper has given its OK |
| P0 (4) | session_01G7qCuiwEwoPLv4B5QqkfBN | uses the library row `power_transformer_above_10mva`; the name did not change |
| Planning lead (6) | session_01G7qCukW1hawXxkvn3ud7Yq | tell it when PR 1, and when OUTAGE-DATA-3 with its final values, is on master |
| Merge lead (6) | session_01G7qCukWLJoRyh4nHLDzqTs | gets `ready for batch <full sha>` |

## Before and after, recommended pack, 2,000 draws (the most allowed)

Before is 05ac647b, after is commit b0fa2cd2, which has the final values. Ranges are the study's own interval. EUE is per study horizon, 18 years in the staged templates.

| Template | LOLE before (h/yr) | LOLE after (h/yr) | EUE before / after (MWh) | Diagram availability before / after |
|---|---|---|---|---|
| Data centre | 62.71 (56.47 to 68.95), fail | 37.06 (30.80 to 43.32), fail | 1711.4 / 785.2 | 0.994487 / 0.997423 |
| Data centre, staged | 50.46 (37.74 to 63.18), fail | 27.46 (17.12 to 37.80), fail | 21609 / 9031 | 0.994487 / 0.997423 |
| Microgrid | 87.60, fail | 1.948, pass | 131.4 / 2.92 | 0.989492 / 0.999315 |
| Microgrid, staged | 87.60, fail | 1.948, pass | 2693.7 / 59.9 | 0.989492 / 0.999315 |
| Hydrogen hub | 1.408 (0.311 to 2.505) | the same | 20.13 / the same | 0 / 0 |
| Hydrogen hub, staged | 0.225 (0.030 to 0.419) | the same | 26.54 / the same | refused: two source buses |
| Ammonia | 0.343 (0.176 to 0.511) | the same | 44.41 / the same | 0 / 0 |
| Concentrator | 0, pass | the same | 0 / 0 | 0 / 0 |
| Hybrid plant | no certificate: the grid cannot be separated | the same | - | refused: no critical bus |

Failure ranking (criticality, EUR per year; the expected unserved energy per year in brackets, MWh):

| Template | Link | Before | After |
|---|---|---|---|
| Data centre | site_transformer | 236,660 (1577.7), first | 97,762 (651.7), second |
| Data centre | grid_import | 122,014 (813.4), second | the same, first |
| Data centre, staged | site_transformer | 188,202 (1254.7), first | 77,744 (518.3), second |
| Data centre, staged | grid_import | 96,883 (645.9), second | the same, first |
| Microgrid | hospital_feeder | 8,761 (58.4) | 195 (1.30) |
| Microgrid, staged | hospital_feeder | 22,025 (146.8) | 490 (3.27) |

The cost curve (stage `frontier`, five shortfall targets) is identical before and after in the five templates that finished. The opt-in `front` stage was not run; O7 says "cost search", so check with the gatekeeper which one is meant.

O2: see issue 02. The shipped staged result does not move; a battery large enough to carry the IT load would read 0.71 ± 0.12 h/yr too low.

Scripts, run from the repo root: `measure.py <backend dir> <out.json> <template> <draws> <stages csv or rbd>` with stages `apply_pack,ens_solve,frontier,mc_certify,fmea_top,assemble`; `show.py <dir of json>`; `o2.py <seed>`. A study takes 20 to 100 s; ammonia and the concentrator take many minutes with several running at once.

## Next, PR 1

1. Wait for CI and fix what it finds; batch the fixes. Finish the test files not listed in `affected-tests.txt`; random-order step.
2. Bring the test list in the PR body up to date. Send the final head to GK A2 and UX, then to the second pass, then to the merge lead.
3. Asked by the former planning lead, not done: the shortfall of all load and of critical load apart.

## PR 2, OUTAGE-DATA-3: the grid connection

Plan sent to GK A2 (12); answer: **GO WITH CONDITIONS**. Nothing is built.

**Source, read on the page:** Bollen 93-E-276, recommended values of Kloeppel et al. (1990): transformer 110 kV/MV 1/30 a year, 120 h (p. 5); 220 kV/MV 1/20, 180 h (p. 5); circuit breaker 110 kV, open, 1/48, 15 h (p. 21). Cable above 15 kV: 1/90.7 per km, 16 h (IEEE Gold Book 1991, Table 42, p. 94); 110 kV cable 1/11 per km, 40 h (Kloeppel, section 9.1.2).

**What the link is:** 132/33 kV in the data centres, 220/110 in the hydrogen hubs and ammonia, 110/33 in the concentrator, 110/110 in the hybrid plant (no transformer), 20/10 or 20/20 in the site form.

**Proposal:** one breaker in series with one transformer where the voltage changes. Line length not counted, named in the row with both figures (0.18 and 3.6 h/yr per km). The IEEE row of 1.956 interruptions a year is not used: it counts the upstream grid.

**The gatekeeper's answers:**
- Q1, which transformer data: B, the same IEEE row as the site transformer (1/65, 1178.5 h). With the breaker 18.4 h/yr; today's assumption is 17.5. Show 4.0 h/yr (Kloeppel) and the 192 h with a spare as the range. A was the Kloeppel set, about 4.3 h/yr. The owner decides between A and B.
- Q2: one transformer, said in the row. Also the owner's, in the same question, because a second one changes the result most.
- Q3: with B the row goes by size, so it covers 220/110 kV. The site form takes it only above 10 MVA, else "assumed, no source" stays. Name that the breaker row is for 110 kV where the voltage differs.

**Conditions:**
1. Before the owner's question, measure O2 for the connection: stores start each week full although the connection is already out. Give the bias per template. If it can change a verdict, the row and the certificate say so, or stores start empty in those weeks.
2. Show that `grid_supply` does not already count the connection's transformer or breaker (CEER report: https://www.ceer.eu/wp-content/uploads/2024/04/7th-Benchmarking-Report-2022.pdf; opens, the definition is not looked up yet).
3. Hybrid plant: import and export are one connection and fail together, not as two independent draws.
4. Line per km not counted, named with both figures.
5. Before and after for all templates with ranges, and the drawn hours of the connection alone against the closed form, as in O1.

**Condition 1 so far** (`o2grid.py <template> <A|B|now> <draws>`, from the repo root): single data centre has no store in the simulation, so no bias. Staged data centre, B, 2,000 draws: difference 0.000 with 14 weeks that begin with the connection out; its only store is 1.1 MW / 4.4 MWh. The hydrogen hubs and ammonia use the single-area sampler (`mc._simulate_blocks`), which the script does not cover yet: it stops with "not the zonal sampler". Concentrator not run.

Constants: `GRID_CONNECTION_FOR`, `GRID_CONNECTION_MTTR_H`; `eh_ipp.py` has its own literals. The owner's question goes to the coordinator as 2 to 4 options, the recommended one first.

## Then

- **PR 3:** a real length field for the hospital feeder that recalculates its rate, because the owner was told the 1 km is editable. `cable_feeder(length_km)` and `hospital_feeder_outage(length_km)` take the length. UX (66) sees the design before any code.
- **After that:** `.scratch/integrated-design/issues/30` on `claude/reliability-network-spec`. Its table of published values needs no product code and can be collected while waiting for a review.
