<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# The sentences of an integrated design, printed by the code

Made from the examples of `test_integrated_design_words.py`; the figures and unit names are test values. A sentence stands at its first case only.

## States of the store

- `none`: No integrated design has been run for this project yet.
- `current`: (no sentence)
- `out_of_date`: This result is out of date: the project has changed since the run. Run the integrated design again.
- `unknown`: It cannot be checked whether this result still fits the project.
- `unreadable`: The stored result cannot be read. A new run replaces it.
- `other_version`: The stored result comes from another version of the app and cannot be read. A new run replaces it.

What changed: the failure data, the solved sizes, the solver settings, the grid code, the app’s own calculation, the network, the goal, the study’s assumptions, the site’s electrical data, a run it uses, other inputs.

## Goal reached

- **Marks:** Reliability goal reached · Not validated: no load flow of the outages
- **Goal:** Lowest investment with expected shortfall of the critical load of at most 3 h a year.
- **Headline:** € 10 of upgrades reach the goal
- **Text:** Expected shortfall of the critical load falls from 9.0, as first dimensioned, to 1.0 h a year, range 0.5 to 2.0. The goal is at most 3.
- **Beside:** This result rests on assumed failure data for “Generator”. [Assets & sizing]
- **Missing for “validated”:** No load flow was run for the outages. Overloads and voltage problems inside the site’s network are not counted, so the real shortfall can be higher.
- **Missing for “validated”:** The model covers one week and repeats it for the whole year. Other weeks can have more load or less wind and sun, so the real figures can be better or worse.
- **Goal row:** Expected shortfall of the critical load | at most 3 h a year | 9.0 | 1.0 | 0.5 to 2.0 | reached
- **Assumed:** Generator: share of the year out of service 3 % (Assumed, template value); Generator: repair time 24 h (Assumed, template value); Generator: price € 10 (Assumed, template value)

## Validated

- **Marks:** Reliability goal reached · Validated
- **Validated:** The outage simulation with load flow, the grid checks and the control strategy all ran on this design, and all of them pass.

## No upgrade needed

- **Headline:** The site reaches the reliability goal without upgrades
- **Text:** Expected shortfall of the critical load: 1.0 h a year, range 0.5 to 2.0. The goal is at most 3.
- **Goal row:** Expected shortfall of the critical load | at most 3 h a year | 1.0 | 1.0 | 0.5 to 2.0 | reached

## Not decided

- **Marks:** Reliability goal not decided · Not validated: no load flow of the outages
- **Headline:** The simulation cannot decide yet whether € 10 of upgrades reach the goal
- **Text:** Expected shortfall of the critical load falls from 9.0, as first dimensioned, to 3.0 h a year, range 2.0 to 4.0. The goal is at most 3.
- **Why:** The goal counts as reached when the whole likely range is within it.
- **Missing for “validated”:** It is not decided whether the goal is reached.
- **Goal row:** Expected shortfall of the critical load | at most 3 h a year | 9.0 | 3.0 | 2.0 to 4.0 | not decided

## Goal not reached

- **Marks:** Reliability goal not reached · Not validated: no load flow of the outages
- **Headline:** No set of the offered units reaches the goal of at most 3 h a year
- **Text:** The closest design brings expected shortfall of the critical load to 8.0 h a year, for € 24: Generator + 2 × Generator. As first dimensioned it is 9.0.
- **Beside:** Offer more or larger units, or change the goal. [Assets & sizing, Reliability goal]
- **Missing for “validated”:** The goal is not reached.
- **Goal row:** Expected shortfall of the critical load | at most 3 h a year | 9.0 | 8.0 | 7.0 to 9.0 | not reached

## No goal

- **Marks:** No reliability goal set · Not validated: no load flow of the outages
- **Goal:** Lowest investment, without a reliability goal.
- **Headline:** No reliability goal is set, so no upgrade was looked for
- **Missing for “validated”:** No load flow was run for the outages. Overloads and voltage problems inside the site’s network are not counted, so the real figures can be worse.
- **Missing for “validated”:** No reliability goal is set. [Reliability goal]

## A grid check fails

- **Marks:** Reliability goal reached · 1 grid check fails · Not validated: no load flow of the outages
- **Headline:** € 10 of upgrades reach the goal, but one grid check fails
- **Missing for “validated”:** A grid check fails: Fault level.

## Load not served, or not known

- **Headline:** The figures are within the goal without upgrades, but the site cannot serve its load even when nothing fails
- **Beside:** The load is not served when nothing fails: why.
- **Missing for “validated”:** The site cannot serve its load even when nothing fails.

Then:

- **Headline:** The figures are within the goal without upgrades, but it is not known whether the site serves its load when nothing fails
- **Beside:** It is not known whether the load is served when nothing fails: why.
- **Missing for “validated”:** It is not known whether the site serves its load when nothing fails.

## Only sets that break a rule

- **Headline:** No set of units within the project’s rules reaches the goal
- **Text:** Expected shortfall of the critical load: 9.0 h a year, range 8.0 to 10.0. The goal is at most 3.
- **Beside:** Without the project’s rule “Island limits”, € 10 of upgrades would reach the goal: Generator. [Solver settings]
- **Goal row:** Expected shortfall of the critical load | at most 3 h a year | 9.0 | 9.0 | 8.0 to 10.0 | not reached

## Unit without a price

- **Headline:** The upgrades reach the goal, but their price is not known
- **Beside:** “Generator” has no price yet. [Assets & sizing]
- **Missing for “validated”:** “Generator” has no price yet, so it is not shown that this design is the cheapest. [Assets & sizing]
- **Assumed:** Generator: share of the year out of service 3 % (Assumed, template value); Generator: repair time 24 h (Assumed, template value); Generator: price € 4 (Assumed, template value)

## A cheaper set is open

- **Beside:** Not settled: Generator for € 4 is cheaper, and it is not decided whether it reaches the goal.
- **Missing for “validated”:** It is not shown that this design is the cheapest that reaches the goal.

## First dimensioning

- **Beside:** The equipment needed even when nothing fails costs € 2 m on top. Together € 2 m.

## Switchgear, then with a unit without failure data

- **Headline:** The simulation cannot decide yet whether € 4 of upgrades reach the goal
- **Text:** Expected shortfall of the critical load falls from 36.6, as first dimensioned, to < 0.1 h a year, range up to 3.1. The goal is at most 3.
- **Switchgear:** Of the 3.1 h/yr at the upper end of the range, 2.7 come from switchgear faults. Their failure rate is assumed, and so is repair around the clock. Without them the goal would be reached. More units do not reduce them; a switchboard in two sections would.
- **Goal row:** Expected shortfall of the critical load | at most 3 h a year | 36.6 | < 0.1 | up to 3.1 | not decided
- **Added:** Added to the upper end of the range: Upper end of the simulation 0.350 h/yr; Switchgear faults · Assumed, library value + 2.700 h/yr; Breaker that fails to open · Assumed, library value + 0.015 h/yr; Upper end with these effects 3.065 h/yr

Then:

- **Headline:** € 4 of upgrades reach the goal
- **Text:** Expected shortfall of the critical load falls from 36.6, as first dimensioned, to < 0.1 h a year, range up to 2.9. The goal is at most 3.
- **Switchgear:** Of the 2.9 h/yr at the upper end of the range, 2.7 come from switchgear faults. Their failure rate is assumed, and so is repair around the clock.
- **Goal row:** Expected shortfall of the critical load | at most 3 h a year | 36.6 | < 0.1 | up to 2.9 | reached
- **Added:** Added to the upper end of the range: Upper end of the simulation 0.185 h/yr; Switchgear faults · Assumed, library value + 2.700 h/yr; Breaker that fails to open · Assumed, library value + 0.015 h/yr; Upper end with these effects 2.900 h/yr

Then:

- **Text:** Expected shortfall of the critical load falls from 36.6, as first dimensioned, to < 0.1 h a year, range up to 6.0. The goal is at most 3.
- **Switchgear:** Of the 6.0 h/yr at the upper end of the range, 2.7 come from switchgear faults. Their failure rate is assumed, and so is repair around the clock.
- **Goal row:** Expected shortfall of the critical load | at most 3 h a year | 36.6 | < 0.1 | up to 6.0 | not decided
- **Added:** Added to the upper end of the range: Upper end of the simulation 3.285 h/yr; Switchgear faults · Assumed, library value + 2.700 h/yr; Breaker that fails to open · Assumed, library value + 0.015 h/yr; Upper end with these effects 6.000 h/yr

Then:

- **Why:** “roof” has no failure data. The goal counts as reached only when every unit has them. [Assets & sizing]
- **Switchgear:** Of the 3.1 h/yr at the upper end of the range, 2.7 come from switchgear faults. Their failure rate is assumed, and so is repair around the clock. Without them the range would be within the goal. More units do not reduce them; a switchboard in two sections would.
- **Missing for “validated”:** No failure data for “roof”. The run takes it as never failing, so the real shortfall can be higher. [Assets & sizing]

## Everything missing

- **Missing for “validated”:** A grid check was not made: voltage unbalance. The load has no figure.
- **Missing for “validated”:** These inputs repeat a shorter run over the year: “wind”.
- **Missing for “validated”:** Faults of the coupler are left out.

## A rule that was not judged

- **Headline:** € 14 of upgrades reach the goal
- **Beside:** Not settled: Generator for € 10 is cheaper, and it is not decided whether it reaches the goal within the project’s rules.

Then:

- **Headline:** The figures are within the goal, but it is not known whether the project’s rules hold
- **Beside:** It is not known whether this design holds the project’s rule “Island limits”. [Solver settings]
- **Missing for “validated”:** It is not known whether the project’s rules hold.

## The goal is missed when the chosen set is simulated again

- **Headline:** € 10 of upgrades reach the goal in the search, but not when simulated again
- **Text:** Expected shortfall of the critical load stays at 9.0 h a year, range 8.0 to 10.0. The goal is at most 3.

## The load is not served even when nothing fails

- **Headline:** The site cannot serve its load, even when nothing fails
- **Text:** Expected shortfall of the critical load: 3.0 h a year, range 2.0 to 4.0. The goal is at most 3.
- **Beside:** The load is not served when nothing fails: 8 MW are short.
- **Goal row:** Expected shortfall of the critical load | at most 3 h a year | 3.0 | 3.0 | 2.0 to 4.0 | not decided

## A cheaper set, and the chosen one has no price

- **Text:** Expected shortfall of the critical load falls from 3.0, as first dimensioned, to 1.0 h a year, range 0.5 to 2.0. The goal is at most 3.
- **Beside:** Not settled: no upgrades and Generator for € 4 may cost less, and it is not decided whether they reach the goal.
- **Goal row:** Expected shortfall of the critical load | at most 3 h a year | 3.0 | 1.0 | 0.5 to 2.0 | reached

## Lowest lifetime cost

- **Goal:** Lowest lifetime cost with expected shortfall of the critical load of at most 3 h a year.
- **Beside:** Not settled: Generator has a lower lifetime cost, and it is not decided whether it reaches the goal.

## Lifetime costs whose ranges overlap

- **Beside:** Not settled: Generator + Generator may have a lower lifetime cost, and it is not decided whether it reaches the goal.

## Every set breaks a rule, the figures are not decided

- **Beside:** This design breaks the project’s rule “Island limits”. [Solver settings]
- **Missing for “validated”:** A rule of the project is broken.

## A failed grid check beside a missed goal

- **Marks:** Reliability goal not reached · 1 grid check fails · Not validated: no load flow of the outages
- **Headline:** No set of the offered units reaches the goal of at most 3 h a year, and one grid check fails
- **Missing for “validated”:** A grid check fails: Voltage.

## Grid checks open as a whole

- **Missing for “validated”:** The grid checks are not decided: no fault level.

## The site without upgrades has no figures

- **Headline:** The simulation cannot decide yet whether the site reaches the goal without upgrades
- **Text:** Expected shortfall of the critical load was not judged: the model has hourly steps.
- **Why:** Expected shortfall of the critical load was not judged: the model has hourly steps.
- **Beside:** There are no figures for the site without upgrades: the solve failed.
- **Goal row:** Expected shortfall of the critical load | at most 3 h a year | not decided | the model has hourly steps.

## One product, unit without failure data

- **Goal:** Lowest investment with at least 99 % of the contract for “Hydrogen”. A missed delivery still counts when it is made up within 30 days.
- **Text:** Hydrogen delivered: 99.5 % of the contract, range 99.0 to 100.0. The goal is at least 99.
- **Why:** “roof solar” has no failure data. The goal counts as reached only when every unit has them. [Assets & sizing]
- **Beside:** Simulated: 1 of 2 sets of units, the cheapest first. More would take too long.
- **Missing for “validated”:** No load flow was run for the outages. Overloads and voltage problems inside the site’s network are not counted, so the real delivery can be lower.
- **Missing for “validated”:** A grid check was not made: voltage. Why.
- **Missing for “validated”:** No failure data for “roof solar”. The run takes it as never failing, so the real delivery can be lower. [Assets & sizing]
- **Goal row:** Hydrogen delivered | at least 99 % of the contract | 99.5 | 99.5 | 99.0 to 100.0 | not decided
- **Assumed:** Generator: share of the year out of service 3 % (Assumed, template value); Generator: repair time 24 h (Assumed, template value); Generator: price € 0 (Assumed, template value)

## Two goals, several periods, unit without failure data

- **Goal:** Lowest investment with expected shortfall of the critical load of at most 3 h a year and at least 99 % of the contract for “Concentrate”. A missed delivery still counts when it is made up within 30 days. This holds in each of 2027, 2030 and 2035.
- **Beside:** Simulated: 1 of 8 sets of units, the cheapest first. More would take too long.
- **Missing for “validated”:** A grid check was not made in 2027: voltage. Why.
- **Missing for “validated”:** No failure data for “roof solar”. The run takes it as never failing, so the real figures can be worse. [Assets & sizing]
- **Goal row:** Expected shortfall of the critical load | 2027 | at most 3 h a year | 2.1 | 2.1 | 1.5 to 3.0 | not decided
- **Goal row:** Expected shortfall of the critical load | 2030 | at most 3 h a year | 2.1 | 2.1 | 1.5 to 3.0 | not decided
- **Assumed:** Generator (2027): share of the year out of service 3 % (Assumed, template value); Generator (2027): repair time 24 h (Assumed, template value); Generator (2030): share of the year out of service 3 % (Assumed, template value)

## Export, unit without failure data

- **Goal:** Lowest investment with at least 97 % of the failure-free export.
- **Text:** Export delivered: 97.5 % of the failure-free export, range 97.0 to 100.0. The goal is at least 97.
- **Goal row:** Export delivered | at least 97 % of the failure-free export | 97.5 | 97.5 | 97.0 to 100.0 | not decided

