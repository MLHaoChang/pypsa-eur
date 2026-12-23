<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E1-29: 06 — The cost of hydrogen leaves out an electrolyser that never runs

Status: ready-for-agent
Found by: E1-27 (#3232), as a question to finance.

## Symptom

An electrolyser that is built and paid for, but makes no hydrogen in the whole horizon, was not in the fleet's cost per kg. The cost of ammonia counts such a plant.

## Rule (finance, 23 December 2026)

- Hydrogen follows the ammonia rule: the idle plant's fixed cost, for its years in service, is in the fleet's cost and in the period's.
- The plant has no figure of its own. A note names it.
- A hub study from before this withholds its cost of hydrogen and says to run it again: it does not tell whether a plant was left out.
