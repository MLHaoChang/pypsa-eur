<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# LG-15: sector process field-gap map

Baseline: master `cf5e8a0b` (2026-12-19). Read-only research; no value admitted, no template, pack or pin changed.
Decision words follow the research protocol: GO / NEEDS INFO / NO GO. "Cleared" means a common clearance in `register/source-consumer-register.json` (LG20-CLEAR, LG01-R1).

## Decision

| Scope | Decision | Blocking source or decision |
|---|---|---|
| H2/NH3 reference pilot (specific consumption: H2 per t, electricity per MWh_NH3, NH3 energy content) | **NEEDS INFO** | TECHNOLOGY-DATA clears only 25 rows, none for these fields (`haber-bosch.investment.{overnight,fom_share,lifetime}` are cleared; 79 rows uncleared). Owner rights question (coordinator, option B): clear the DEA-FUELS efficiency/input cells from the workbook's CC BY 4.0 line as their own clearance PR. |
| H2/NH3 balance of the shipped template | **GO (read only)** | Arithmetic of the shipped numbers only, `test_lg15_ammonia_process_balance.py`; says nothing about the numbers' source. |
| Mining (concentrator) workload data | **research, no new consumer** | `eh_concentrator_staged` ships kWh/t as synthetic template data; no cleared source and no ore-grade transfer (LG-15-04: no generic recipe, no transferable performance claim). |
| DC workload / process data | **research, no new consumer** | `dc-arch-*` and `dc-business-case` rows are assumed ranges; no cleared source. |
| Process to 3D building link | **NO GO (not this ticket)** | Needs #711 runtime; publishing a recipe cannot create the binding or an electrical link. |

## Field map by sector (implemented = the field is in the built network or ledger today)

| Field | Ammonia / H2 (`eh_ammonia_staged`) | Mining (`eh_concentrator_staged`) | DC (`eh_datacenter*`) |
|---|---|---|---|
| Product unit, purity | implemented: `buses.mwh_per_t` 5.166 (LHV), `throughput_unit` t/d; purity not modelled | implemented: t/MWh efficiency per process link; grade not a field | not a process product; no unit |
| Input carriers | implemented: electricity (bus0), H2 (bus2), `specific_energy_kwh_per_t` | implemented: electricity, ore feed (bus2) | electricity, cooling load only |
| Auxiliary power/heat/water | planned: ASU 0.33 MWh/t listed, not added (ledger) | not modelled | not modelled |
| Conversion yield | implemented: 1/0.2473 MWh_NH3 per MWh_el, 5.93 MWh_H2/t | implemented: per-line kWh/t, synthetic | n/a |
| Min load, ramp, min up/down | implemented: 0.4, 0.2/h, 24 h / 8 h; ledger source `synthetic` | implemented: mill/flotation `p_min_pu`, restart time; synthetic | not modelled |
| Start-up cost | implemented as 0 (lost tonnes price a stop) | 0 | n/a |
| Planned maintenance | planned: not a field | planned: not a field | planned: not a field |
| Costs | implemented, cleared: HB capex/FOM/lifetime (DEA-FUELS, pack 2026-10-26); NH3 tank rows uncleared (Morgan 2013 / guesstimate, rights unverified) | synthetic | assumed ranges |
| Capacity-year | implemented: 160 t/d x 365 = 58,400 t/y; delivery 18,250 / 36,500 / 54,750 t/y (2027/2030/2035), period weights 8760 h | 8,760 h per period | n/a |

## Acceptance record (LG-15-01..05)

| ID | Result | Evidence |
|---|---|---|
| LG-15-01 | met (shipped numbers) | Independent hand arithmetic from literals, one killing mutant per figure; tolerance rel 1e-9. |
| LG-15-02 | met | Ledger labels min load, min up/down and ramp `synthetic`; the three energy rows `sourced`; no restart cost is claimed sourced. |
| LG-15-03 | met | Annual tonnes per period equal the stated t/d x 365 once; 3 x 8760 h; no total row. |
| LG-15-04 | not exercised | No mining source admitted; nothing to transfer. Follow-up with the first cleared mining source: test that a different commodity or grade yields no generic recipe. |
| LG-15-05 | **not met as written** | `assign_native` already links a building to an existing model element (`services/site_scene/verdicts.py`) and only `show_connectivity` refuses (`not_in_this_slice`, electrical topology). No refusal stops a process-to-building link, so no test is written. Follow-up (needs #711 runtime): "Request a process-to-building link before #711 runtime exists. Unavailable capability is explained; no fabricated scene or physical/electrical link." |

## Rights finding (LG01-R1)

The shipped template already ships uncleared TECHNOLOGY-DATA/DECHEMA consumption values (labelled `sourced`, upstream config). That is a rights question about shipped data, not introduced here. Follow-up ticket: rights review of the DEA-FUELS efficiency/input cells (Haber-Bosch electricity-input, hydrogen-input; ASU nitrogen-input), then a clearance PR if the owner chooses option B. The NH3 tank rows stay in the open E7 question.
