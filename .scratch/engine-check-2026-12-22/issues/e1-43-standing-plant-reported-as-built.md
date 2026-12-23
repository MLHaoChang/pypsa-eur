<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E1-43 With two plants of a kind, only the first obeys its limits per period; and a standing plant is reported as built

Status: ready-for-agent (session_01G7qCunu65TwcJf3FSH2pXE, right after #3177)
Rank: A (GK A)
Found by: the builder of the cost and power limit fixes, 2026-12-23, on master 616a088a. No shipped template has limits per period.

An asset with an existing size and limits per period. Example: a 10 MW plant serves 8 MW for two periods and may grow by 20 MW in each. The solve builds nothing (cost 640, right). The app then stores 18 MW as the plant's size and "8 MW built in 2030".

Cause: `services/vintage_service.py`, the repair for sizes that PyPSA didn't write back. When no stage has a size, it takes the standing plant's own output for a missing stage. Everything that reads the built size is wrong after it: capacity table, costs, finance.

## Fix

Use that repair only where nothing stood before; the check after it already covers a real shortfall. Say in the PR which stored results must read out of date.

## Tests with values that must come out

- The example: size 10 MW, nothing built, cost 640.
- The same with a load of 25 MW: 15 MW built in the first period, once.
- A new plant (nothing standing) whose sizes PyPSA did not write back: the repair still works as today.
- Every kind of asset with limits per period (generator, link, storage unit, store, line, transformer).

## Cause found, bigger than filed (2026-12-23, by the builder)

When two or more plants of the same kind (generators, links, storage) have limits per period, only the first obeys them. The others also grow on their own, up to their overall limit, and the size they choose is never reported. So the solve itself is wrong there, not only the report. The old repair from the output hid this, and made 18 MW out of a standing 10.

In 69 of 120 random plans on master a heat pump ran with a size of 0 everywhere; with the fix (one line) 0 of 120, and every reported size equals the solve's. No template uses limits per period. Users' projects with two such plants must be solved again and read out of date.

Extra tests: two and three plants of each kind, each limited to a different size per period; every size within its limits, reported size equal to the solve's.
