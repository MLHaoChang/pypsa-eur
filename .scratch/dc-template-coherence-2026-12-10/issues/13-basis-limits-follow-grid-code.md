<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Study-basis grid limits follow the grid-code profile

Status: ready-for-agent
Blocked by: #2533 (DC 40b S2) merged
Type: enhancement
Model: Opus. Review: GK A.
Size: S
Confidentiality: SAGC-1. Public standards (SAGC May 2026, IEC TR 61000-3-6/-3-7, EN 50160) and generic engineering only.
Parent: `../README.md` in-flight table (DC 40b S2 conflict).

## Problem

The study basis (§8 "What this study must meet", Expert Solver settings › Study basis) holds generic limits for flicker, voltage band and frequency ("Short-term flicker severity 0.8", "0.9 to 1.1 per unit", "between 49 and 51 Hz"). The selected grid-code profile holds its own (readiness "Flicker severity … Limit: 0.6 Plt", grid checks "PCC voltage 0.900–1.118 pu (DCC Annex II)", island "47.5–51.5 Hz"). DC 40b S2 (#2533) makes the basis criteria overridable. Owner decision DC40B-BASIS-1 already made the Goal criteria follow Goal; the grid criteria have no such rule, so the two sources can be edited apart.

## Acceptance criteria

- [ ] A basis criterion that the selected profile states (flicker Pst/Plt, voltage band, frequency range, THD, unbalance) reads the profile value with source "Grid code", like the Goal criteria read Goal.
- [ ] The basis override route refuses those criteria with a sentence naming the profile field to change, or the owner rules otherwise.
- [ ] Changing the grid code marks a stage that judged one of them out of date.
- [ ] Test: switch profile → basis criteria change; override refused.

## Likely files

`backend/services/study_chain/basis.py`, `backend/services/grid_code_setting.py`, `backend/routers/study_chain.py`.

## Coordinate with

#2533 (DC 40b S2). Raise with GK A before or after it merges; do not change its files from this issue until it has.