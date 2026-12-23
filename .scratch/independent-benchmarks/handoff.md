<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Independent benchmarks (P12): what each package gets

Status: ready for review

Files, all under `pypsa-gui/backend/tests/`: `test_independent_benchmarks.py`, and in `benchmark_data/` `rbts_network.py` (sourced data), `site_cases.py` (cases and `EXPECTED`), `site_reference.py` (the exact calculation, no backend import).

## Tested now

The outage simulation against an exact hourly chain with three units, a shared cause and a battery together. Switching off the battery or the shared cause gives a figure more than ten standard errors away.

## Handed over, because the engine has no such part yet

The package adds the test that points its engine at the case. Nothing is skipped or expected to fail on master.

| Case | Package | Expected value | Feature off |
|---|---|---|---|
| Two transformers at 45 % and 60 % | P3, P4 | 0.2822 and 99.15 h/yr | 60 % is the case where one is too few |
| The same with 10 % shared cause | P4 | 5.226 h/yr | 0.2822 |
| Tie between two boards, 45 % | P3b | 0.2822 h/yr if it closes, 99.15 if it fails; a chance in between mixes them | the other value |
| Board with a battery, no genset, one week | P4, issue 31 | held 14.3521 h and 31.7745 MWh; with a stated control 12.7041 h and 28.5898 MWh | without a battery 14.3521 h and 31.9079 MWh |
| The same with a genset that is not moved for an overload | P4 only | held 14.2922 h, with a stated control 12.6937 | 14.3521 without a battery |
| Four buses, units free to move | P4, S3's benchmark switch | 145.40 h/yr, least cut 2,091.2 MWh/yr | 65.49 and 1,292.1 without limits, 55.19 h/yr without line outages |
| RBTS, units free to move | P4 | 0.94752 %, published; 0.94739 % and a mean cut of 0.11676 MW, published | 0.83416 % without line outages |
| RBTS with the ratings of the source | P4 | 0.97634 %, calculated here, not published | 0.94751 % without limits |
| Best of 30 sets, transformer against genset | P6 | transformer at a price of 3.0, two gensets at 4.5 | the other set |
| Best of 30 sets with a fault-level check | P6, P7 | two large gensets | three small ones, which break the check |

Without a genset, "held" and "no battery" have the same hours and differ only in energy, so a test must compare the energy too. The case with a genset does not fit issue 31: at the grid connection a genset picks up as soon as one connection fails (GK A2 (14)).

`EXPECTED` also holds energy and outages per year. The static cases (transformers, tie) count outages in continuous time; the weekly board counts shortfalls that begin after the first hour, in hourly steps.

## For issue 07 of the integrated design

**"RBTS with sourced data; limits switched off turns the test red" cannot be met with a published figure.** Both papers' figures follow from the sourced tables without line limits, to 1 part in 100,000. The remaining gap (0.0000075 percentage points) has no explanation yet; no pair of limits, one for lines 1-3 and one for the others, closes it. The papers do not state their ratings. So the 3 % gap in the network spec was not a data error: the prototype's branch table equals the source. For the limits, use the four-bus case and the 0.97634 %, named as calculated.

## Not covered

- Two or more batteries. Issue 07's own chain with two gensets, two batteries and three branches is still needed.
- Figures without moving the units (REL-NET-REDISPATCH-1) on the meshed networks: the order in which units follow is the engine's rule, and P3 has not fixed it in code. The board cases do follow the rule.
- An AC load flow, voltage, switching time, a tie's own test interval, planned outages.
- RBTS with the pairs of lines on a common right-of-way: the data are in `rbts_network.py`, no published figure was found.
- RBTS indices per bus from the 1990 paper: no copy that could be opened.

## Templates (ALL-TEMPLATES-1)

The benchmarks use no template: "does not differ by template" for all nine, as in issue 22.
