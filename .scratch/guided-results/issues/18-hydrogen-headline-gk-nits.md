<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 18 Hydrogen headline cards: one shared kg constant and a route test for `run.cfg`

Status: ready-for-agent
Model: claude-sonnet-5-5
Review: GK A
Blocked by: 11 merged, PG 14 (#2409) merged
Size: S
Source: #2413 review (GK A nits, not blocking)

## Problem

- `services/results/headline_kpis.py` repeats lcoh's `0.03333` MWh per kg of hydrogen as `_MWH_PER_KG_H2`. Share one constant with `services/results/lcoh.py`.
- No route test says the headline's lcoh read takes `cfg`, `result_df` and the price limit from the same `run` as the other cards, not the live config. It matters once a stale run is served from its solve-time copy (#2409).

## Acceptance criteria

- [ ] One constant for the kg conversion, used by `lcoh.py` and `headline_kpis.py`; no figure changes.
- [ ] A route test for `GET /results/headline_kpis` on a study run whose config differs from the live one: the hydrogen cards equal `get_lcoh` for that run.
