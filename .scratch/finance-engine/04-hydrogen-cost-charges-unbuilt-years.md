<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 04 (E1-27) — The cost per kg of hydrogen charges a plant for years before it is built

Status: built; partly done (#3232), checked 2026-12-30; left: An old saved hub report for a multi-period study solved with multi-investment-periods switched off still shows the too-high ammonia cost without saying it is out of date.
Found by: the measurement for E1-26 (stages of limits per period in the cost breakdown).

## Symptom

In a project with several investment periods, `/results/lcoh` and `/results/lcoa` multiplied each plant's annual capital cost and fixed O&M by all years of the horizon. A plant built in 2035 paid from the first period on, and a retired plant went on paying. The solve, the cost breakdown and the Compare page charge the years in service only.

## Measured on master 4b07bcfc

| Template | Cost of hydrogen before | after |
|---|---|---|
| `eh_h2_hub_staged` | 2.25 €/kg | 1.93 €/kg |
| `eh_ammonia_staged` | 1.59 €/kg | 1.34 €/kg |

The cost per tonne of ammonia in `eh_ammonia_staged` does not move: its synthesis plant stands from the start. The other staged templates have no hydrogen plant.

## Rule

Each plant pays for the years it is in service, by its own build year and lifetime: `period_utils.active_period_years`, which every other surface uses. Its energy, running costs and product are the solved dispatch, which is zero outside those years.

- A hub report stored before this, of a study with several investment periods, no longer shows these two costs: it says that they are out of date and to run the study again. The stored record is not changed.
- `/results/lcoh` gives the fixed cost over the years in service (`capex_eur`), so that the horizon's tile and column add up to the cost beside them. They showed one year's cost.

## Not covered

- Stages of limits per period (E1-26).
- The hub report's cost per MWh, which divides the cost of all years by one year's energy per period. Own issue.
