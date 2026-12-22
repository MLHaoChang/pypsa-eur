<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E1-04: A plant with a constant availability shows curtailment it does not have

Status: needs-triage
Rank: A

The Curtailment tab reads a constant availability as 100 % as soon as any other plant has an hourly profile.

**Reproduction.** 1 MW geothermal plant, availability 0.8, running at 0.8 MW, beside a solar profile. Run `PYTHONPATH=pypsa-gui/backend:. python .scratch/engine-check-2026-12-22/harness/e1_findings.py` (case e1-04).

| | |
|---|---|
| Engine | 0.2 MW curtailed in every hour |
| Right | 0 MW |

Second route: the carrier table of the same solve shows 0.

**Who sees it.** Anyone with such a plant beside solar or wind.

**Line at fault** (under `pypsa-gui/`). `backend/services/results/curtailment.py:55` (`fill_value=1.0`)

**Fix and test.** Fill from the typed `p_max_pu` (PyPSA `get_switchable_as_dense`). Test: the case above gives 0.
