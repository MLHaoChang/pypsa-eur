<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 05 (E1-28) — The hub report's cost per MWh is several times too high in a staged project

Status: done (#3249)
Found by: the search for E1-27 (years in every cost per unit).

## Symptom

The Energy Hub study divides its cost at the target by the energy it served. In a project with several investment periods the cost covers all years, discounted, but the energy was one year of each period, not discounted.

On every project the energy also:
- left out constant loads when another load has a profile,
- left out the load growth per period,
- counted hydrogen, ammonia and concentrate as MWh of electricity.

The cost had a fault of its own. With discounted periods, the penalty for unserved energy was taken off undiscounted, so the cost at the target came out too low, even below zero.

## Rule

- The energy is the electricity demand less the unserved part, over the same years and with the same weights as the objective.
- A hub that also makes a product has no cost per MWh (owner decision BC-LCOE-2). It says so and points to the cost per kg or tonne.
- The penalty for unserved energy is taken off as the objective holds it.
- A report stored before this no longer shows a cost per MWh and says to run the study again (OLD-PROJECTS-1).
