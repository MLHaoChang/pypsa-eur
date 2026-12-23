<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 04 — The cost per kg of hydrogen charges a plant for years before it is built

Status: built
Found by: the measurement for E1-26 (stages of limits per period in the cost breakdown).

## Symptom

In a project with several investment periods, `/results/lcoh` and `/results/lcoa` multiplied each plant's annual capital cost and fixed O&M by all years of the horizon. A plant built in 2035 paid from the first period on, and a retired plant went on paying. The solve, the cost breakdown and the Compare page charge the years in service only.

## Measured on master 4b07bcfc

| Template | Cost of hydrogen before | after |
|---|---|---|
| `eh_h2_hub_staged` | 2.25 €/kg | 1.93 €/kg |
| `eh_ammonia_staged` | 1.59 €/kg | 1.34 €/kg |

The cost per tonne of ammonia in `eh_ammonia_staged` does not move: its synthesis plant stands from the start. The other templates have no hydrogen plant built later.

## Rule

Each plant pays for the years it is in service: `period_utils.active_period_years`, which every other surface uses.
