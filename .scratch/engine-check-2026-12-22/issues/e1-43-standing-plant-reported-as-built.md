<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E1-43 A plant that stood before is reported as built, although nothing was built

Status: ready-for-agent (session_01G7qCunu65TwcJf3FSH2pXE, right after #3177)
Rank: A proposed, GK A (74) decides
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
