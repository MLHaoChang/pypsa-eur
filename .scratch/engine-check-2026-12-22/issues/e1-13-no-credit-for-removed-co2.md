<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E1-13: Carriers that remove CO2 get no credit from the CO2 price, and this is not stated

Status: needs-triage
Rank: D

Negative emission factors are dropped when the CO2 price is applied.

**Reproduction.** Carrier with -0.3 t/MWh, 100 EUR/t. Run `PYTHONPATH=pypsa-gui/backend:. python .scratch/engine-check-2026-12-22/harness/e1_findings.py` (case e1-13).

| | |
|---|---|
| Engine | 4 380 000 EUR (no credit) |
| Right | 1 752 000 EUR if removals are paid |

Second route: hand sum. Whether removals are paid is a choice, not a fact.

**Who sees it.** Anyone modelling biomass with CO2 capture.

**Line at fault** (under `pypsa-gui/`). `backend/services/solver/assumptions.py:794`

**Fix and test.** State it next to the CO2 price field, or credit it by choice.
