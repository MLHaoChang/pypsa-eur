<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Switched-off loads count in the reliability figures

Source: part 3 of `.scratch/gridspine-coherence-2026-12-22/issues/21-small-import-and-adequacy-gaps.md`. The other parts of that issue stay there.

## Reproduced on master 5e64adbec

Data-centre template, `repro/C/s1_inactive_load.py`, `it_load.active = False`: the optimisation's supply falls from 421,398 to 101,310 MWh. The demand of the reliability engines stays at 406,771 MWh. PyPSA leaves a load with `active = False` out of the balance. It still writes that load's `loads_t.p`.

## Change

One reader, `demand.loads_in_service(n)`: the load names PyPSA counts (`activity.active_mask(n, "loads", "ALL")`; a Load has `active` only, no build year or lifetime). Every reader below that adds up MW or MWh takes its names from it.

| File | What reads the load | Effect today |
|---|---|---|
| `copt.py` `fleet_and_residual` | COPT, Monte Carlo, ELCC, both loops | shortfall hours and energy too high |
| `critical_feeders.py` pocket load | critical-load shortfall | too high |
| `rbd.py` `_critical_peak` | reliability diagram's demand | downtime too high |
| `site_peak.py` `load_split`, `named_load` | site peak, ride-through reserve, backup sizing | sized too large |
| `eh_setup.py` `_peaks` | suggested critical bus and hub | wrong suggestion |
| `eh_report.py` `served_energy_mwh_from_network` | cost per served MWh | **too low, so too good** |
| `levers.py` `annual_electrical_demand_mwh` | energy share of the import | too high a demand |
| `archetypes.py` `_component_load` | which part is the hub | wrong choice |
| `stress_bundle.py` | the year's load for the stress days | too high |
| `process_loss.py` `_delivered` | lost tonnes, reads `loads_t.p` | too high |
| `sizing_loop_runner.py` `_bus1_load` | the import's load check | too high |
| `solver/adequacy.py` ENS cap (site and zones), `period_demand` | the solve's own reliability limits | allowed shortfall too generous (**too good**), margin demand too high |

Not changed: `stress.py` (scales stored values), `dtc.py` and `island_survival.critical_state` (which loads are tagged, not how much they draw), `metrics.py` and `multi_energy.py` (sort results by carrier).

## Questions for the gatekeeper

1. A critical load that is switched off: it draws nothing, so it adds no shortfall. Proposed: the study says which critical loads are off, in its notes, so a figure of 0 h is not read as "covered".
2. All critical loads off: proposed is "not evaluated" with the reason, not 0 h.
3. The ENS cap changes a solve (smaller allowed shortfall when a load is off). Proposed: in this PR, since the cap and the check must read the same demand.
4. Files outside `services/adequacy/` and the solver (43 more read loads) stay out. Proposed: a separate issue with the list.

## Tests

- One per row of the table: a two-load network, one load off, equals the same network with that load removed.
- The same networks with every load on: unchanged to the bit.
- An investment-period axis.
- Nine templates before and after. No template ships a switched-off load, so no change is expected.

## Overlap

`levers.py`: #3060, #3116, #3137. `rbd.py`: #3080, #3099. `critical_feeders.py`: #3101. One line changes in each.
