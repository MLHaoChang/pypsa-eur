<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 42 The search for every site, also from the assistant and Guided

Status: plan; the wording is in #3288
Size: M
Review: GK app, GK A2, UX
Blocked by: 01, 37, 02 (G1, G3); full use with 06 and 08
Finding: E4-47 (rank A proposed)

**Goal:** Every site can ask for the cheapest design that reaches its goal: a template, an own model, a site made by the assistant or in Guided.

**The case:** hospital, 6 MW peak, three diesels of 2 MW, 12 MW connection, goal 2 h/yr: 0.25 h good, 16 h bad. The sizing loop said "can't be reached" without trying a fourth diesel. It only lowers a limit on unserved energy, and the plan had none.

## Conditions

1. **One entry point.** Guided, Expert and the assistant start the same job with the same input; no search of their own.
2. The units on offer come from the site's facts and the library (06), never from a template. A site without a template gets facts from its network (G1). What it lacks is asked for before the start, all at once.
3. No default "always one spare": the search decides by cost.
4. **"Out of reach" only if every allowed addition was tried,** and then "with what is on offer". Until the search is there, the loop names what it does not try and offers the search instead.
5. The search starts from the site's solved plan with the project's own settings, new batteries and engines included, and rounds units to whole ones. Every design keeps the project's own rules, such as the off-grid rule; a set that breaks one is not offered.
6. Every unit bought by the plan can fail, batteries included.

## Values that must come out

- The hospital: 3, 4 and 5 diesels, with and without a second transformer, good and bad case with ranges (E4-47, measured first). The cheapest that reaches 2 h/yr, or "not decided".
- The same site made in Guided, by the assistant and by hand gives the same input and the same answer.
- One-year data centre: 4 + 2 engines are not offered, since they break the off-grid rule (76.67 MW needed). Mutant: rule left out.

## Templates (ALL-TEMPLATES-1)

All nine start it from Guided and Expert; the hybrid plant and product sites once 41 is in.
