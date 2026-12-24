<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E4-55: the reliability diagram and the failure table of a staged plan use the last stage's peak without saying so

Status: ready-for-agent
Rank: B proposed (GK A2 confirms)
Area: E4
Found by: the builder of #3344; it was there before that PR

## What happens

On a plan built in stages, the reliability diagram and the failure-mode table take the critical peak of the last stage for the whole plan. The pages don't say so. Reported for the staged data centre with the cooling counted as critical:

| Stage | Critical peak | Hours a year down |
|---|---|---|
| 2027 | 17.0 MW | 20.6 |
| 2030 | 34.1 MW | 22.6 |
| 2035 | 51.1 MW | 38.1 |

The gas units (40 MW) carry the critical load alone in 2027 and 2030, not in 2035. Read as one figure, the plan looks worse in its first years than it is.

## What it should do

Owner's rule for staged results: the worst stage leads, all stages are listed. So the diagram's figure and the failure table name the stage they are for, and the figures of every stage are on the page. The yearly damage per failure uses each stage's own load; a total over the plan says how it adds the stages.

## Checks

- The table above, worked out by hand per stage.
- A plan whose worst stage is not the last one.
- A plan with one stage reads as today.
- Report and workbook carry the same figures and stage names.

## Order

On top of #3344.
