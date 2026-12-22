<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E1-19: With a reserve product a battery charges and discharges in the same hour

Status: ready-for-agent
Rank: D

The solve lets a full battery burn free power by running both ways, which frees room for a little more reserve.

**Reproduction.** `eh_ipp_hybrid` with one upward product of 1 h at 5 to 28 EUR/MW per hour. `bash .scratch/engine-check-2026-12-22/repro/e1b/run.sh reserve <folder>` and `run.sh reserve_one_way <folder>` (the same with one direction per hour), then `show_case.py`.

| | Engine | One direction per hour |
|---|---|---|
| Hours with both directions | 48 of the modelled hours, 1 597 MWh a year | 0 |
| Reserve income | 7 148 780 EUR | 7 144 973 EUR |
| Objective | -19 734 951 EUR | -19 734 375 EUR |

**Who sees it.** Anyone with a reserve product on a site with curtailed or cheap power. The error here is 0.05 % of the income; the dispatch chart shows both directions at once. Without a product the same site never does it.

**Line at fault.** `services/solver/reserve_products.py`: the power row uses discharge minus charge, and nothing forbids both.

**Fix and test.** Report the overlapping MWh with the reserve result; a yes/no variable per hour is exact and took 29 s instead of 8 s here. Test: the case above.
