<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Hand-off: sourced failure data in the templates (OUTAGE-DATA-1 to -3)

Written 22 December 2026, about 12:53Z. Branch `claude/sourced-outage-data`, base master 05ac647b. **PR 1 is built and pushed. No PR is open.** The earlier plan, with conditions O1 to O9 in full, is in this file at commit 968a46a4.

## What PR 1 contains

- `services/adequacy/bop.py`: rows `power_transformer_above_10mva` (1/65, 1178.5 h, 192 h with a spare), `mv_cable_per_km`, `mv_cable_termination`; `bop_component(spare_on_site=)`, `series_rate_and_repair()`, `cable_feeder(length_km)`. `step_up_transformer` says its 336 h is assumed, no source.
- `project_templates/eh_templates.py`: the data centres' transformer and the microgrids' feeder call those functions. `outage_ledger()` is added in `template_meta()`, so it covers shipped and entered years. `grid_import` (and `grid_export` in the hybrid plant) marked "assumed, no source" in seven templates and `eh_site.py`; values unchanged.
- `flow_service.py`, `study_chain/data_gaps.py`: outage rates show three significant figures. The stored value and the acknowledgement keep all digits.
- Sidecars and `templateParity.generated.json` regenerated. Release note `doc/release-notes.d/claude-sourced-outage-data.md`. Issues 02 (O2 and the guard at `eh_study.py:628`) and 03 (grid supply rows lost on entered years); issue 01 updated (O9).

## Reviews

| Who | Session | State |
|---|---|---|
| GK A2 (11) | session_01G7qCunKsZWuLXi6atkwAr8 (now GK A2 (12)) | exception for `site_transformer` accepted if the O1 test passes on the PR head and the body says so; `frontier` is the right stage; no code OK |
| UX (66) | session_01G7qCuo5vSsVxFTLKPHe9qg | GO on the six labels and the notes ("assumed, no source" stays); wants two crops in the PR; told about the digits change; no OK on a head yet |
| Second pass (14) | session_01G7qCukauPd98ULVQMoALzN | wants the PR number and full head sha when the PR is open |
| P0 (4) | session_01G7qCuiwEwoPLv4B5QqkfBN | has the row's name; tell it if review changes the name |
| Merge lead (6) | session_01G7qCukWLJoRyh4nHLDzqTs | gets `ready for batch <full sha>` |

**Settled with the gatekeeper.** `test_energy_hub_templates.py::test_template_is_feasible_tagged_and_mttr_safe` allowed no repair time above 168 h. It now keeps that limit for every generator and link and names one exception: `site_transformer` in the two data centres, exactly 1178.5 h.

## Test state

- Passed on 894aea8c's code: `test_energy_hub_critical_feeder.py` (with the O1 test, 40,000 draws, and the 0.01 / 8 h control that still fails), `test_adequacy_bop.py`, `test_adequacy_rbd.py`, `test_adequacy_ram.py`, `test_study_chain_availability.py`: 261 tests.
- Passed after the digits change: only the five new tests for it.
- **Not seen to pass:** all of `test_template_outage_data.py` in one run on the final code; `test_energy_hub_templates.py` after its edit; `affected-tests.py` (about 100 files; started, not finished).
- **Not run:** `prepush.sh`, `mutants.py` on `bop.py`, `mp-code-review`, any frontend test.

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

1. Finish the missing before and after runs and the tests above.
2. `mutants.py`, `mp-code-review`, `prepush.sh`. Get the gatekeeper's ruling.
3. The planning lead (now (6), session_01G7qCukW1hawXxkvn3ud7Yq, to be told the final values when OUTAGE-DATA-3 is on master) also asked for `step_up_transformer` at half and double the repair time (trial: 1.0, 2.1 and 4.2 h/yr for the transformer alone), and for the shortfall of all load and of critical load apart, which is not measured.
4. Two crops for UX: the "to check" list and the assumptions table (`scripts/coord/shots.sh`).
5. Open the PR with every figure above, then tell GK A2, UX and second pass.

## Then

- **PR 2, OUTAGE-DATA-3:** published data for the grid connection in all seven templates and the site form. It now ranks first in both data centres. Constants: `GRID_CONNECTION_FOR`, `GRID_CONNECTION_MTTR_H`; `eh_ipp.py` still has its own literals. Lead, seen only in search results: IEEE survey of utility supplies, single circuit, 1.956 failures a year at 1.32 h (Gold Book 1997). Avoid counting upstream grid failures twice with `grid_supply`.
  Leads found by opening the documents, page numbers still to be read off:
  - Bollen 93-E-276: 110 kV circuit breaker, open: one failure in 48 years (37 to 63), 15 h (12 to 24); 110 kV/MV transformer: 30 years (20 to 45); cable above 15 kV, 1972 IEEE survey (Table 44): 90 years (50 to 450), 16.0 h, length unit to be checked.
  - Nordic and Baltic Grid Disturbance Statistics 2018 (ENTSO-E), Table 6.4.1: faults and permanent faults of 100-150 kV overhead lines per km; no repair times found in it.
  - The 1.956 a year and 1.32 h row counts interruptions of the utility's supply, so with `grid_supply` it would count the upstream grid twice.
- **PR 3:** a real length field for the hospital feeder that recalculates its rate, because the owner was told the 1 km is editable. `cable_feeder(length_km)` and `hospital_feeder_outage(length_km)` take the length. UX (65) waits for the design before any code.
- **After that:** `.scratch/integrated-design/issues/30` on `claude/reliability-network-spec`.
