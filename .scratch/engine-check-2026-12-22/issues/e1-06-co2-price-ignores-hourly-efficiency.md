<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E1-06: The CO2 price ignores an uploaded hourly efficiency

Status: needs-triage
Rank: A

CO2 is charged on the single efficiency value (default 100 %) even when an hourly efficiency series is uploaded; the emissions report uses the series.

**Reproduction.** 10 MW gas plant, 0.2 t/MWh fuel, hourly efficiency 50 %, 100 EUR/t. Run `PYTHONPATH=pypsa-gui/backend:. python .scratch/engine-check-2026-12-22/harness/e1_findings.py` (case e1-06).

| | |
|---|---|
| Engine | 1 752 000 EUR CO2 |
| Right | 3 504 000 EUR (87 600 MWh x 0.4 t x 100 EUR) |

Second route: the app's own emissions figure times the price.

**Who sees it.** Anyone who uploads an efficiency series; the time-series upload accepts any time-varying attribute.

**Line at fault** (under `pypsa-gui/`). `backend/services/solver/assumptions.py:832,872`

**Fix and test.** Use the dense efficiency series, as `services/co2_override.py` does. Test: the case above.
