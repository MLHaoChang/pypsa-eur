<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 76 — The weak-grid pack splits the rating evenly over ties of unequal p_max_pu

Status: needs-triage
Review: GK A
Blocked by: none
Size: S
Source: te 51 (GK A 46 ask 5 on #2414)
Severity: wrong figure (study over-states import)
Area: GK A (engine: `services/adequacy/archetypes.py` weak_flexible writes, around line 505)

## What

A weak-grid study takes the import Links' summed `p_nom` (their rating, te 51 option (a)) and the pack writes it back split evenly over the Links (`each = import_p_nom_mw / k`), keeping each Link's `p_max_pu`. With one Link, or Links of equal `p_max_pu`, the study's limit is the one readiness shows. With ties of 30 MW at `p_max_pu` 0.5 and 10 MW at 1, readiness shows 25 MW (15 + 10) but the study writes 20 MW on each, so it runs on 30 MW (10 + 20).

This is master's split; te 51 made the readiness figure honest, which exposes it.

## Expected

The study's limit equals readiness's: the pack keeps each Link's own `p_nom` when the cap is the network's own rating (no rewrite), or splits so each Link's `p_nom × max p_max_pu` keeps its share of the limit.
