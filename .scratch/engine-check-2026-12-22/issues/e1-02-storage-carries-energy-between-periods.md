<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E1-02: Storage makes free energy by filling in a short period and emptying in a long one

Status: needs-triage
Rank: A

Hand-built storage on a staged project closes its cycle over all periods together, so the state of charge crosses years and is multiplied by unequal period lengths.

**Reproduction.** Lossless 5 MW / 4 h battery, flat price of 100 EUR/MWh, periods of 5 and 20 years. Run `PYTHONPATH=pypsa-gui/backend:. python .scratch/engine-check-2026-12-22/harness/e1_findings.py` (case e1-02).

| | |
|---|---|
| Engine | 208 050 000 EUR (109 500 MWh served that nobody generated) |
| Right | 219 000 000 EUR |

Second route: the same network with the per-period flag set costs 219 000 000 EUR. The staged templates set that flag and a repo test requires it of them (`tests/test_staged_storage_cyclic.py`).

**Who sees it.** Anyone who adds a battery or store by hand to a staged project. The form does not offer the flag.

**Line at fault** (under `pypsa-gui/`). `backend/services/asset_schema/not_offered.py:98,112,119,120` (flag not offered); nothing sets it at solve time

**Fix and test.** Set the per-period cycle flag at solve time for every cyclic storage on a staged project, and start each period afresh for the others. Test: the case above costs 219 000 000 EUR.
