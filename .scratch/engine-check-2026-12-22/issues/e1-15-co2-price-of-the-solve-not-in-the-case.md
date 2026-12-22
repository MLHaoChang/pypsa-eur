<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E1-15: The CO2 price of Solver Settings is paid in the solve and missing in the investment case

Status: ready-for-human
Rank: A

The solve chooses sizes and dispatch with the CO2 price; the investment case then books no CO2 cost on either side and does not say so.

**Reproduction.** `eh_microgrid` with 0 and with 100 EUR/t. `bash .scratch/engine-check-2026-12-22/repro/e1b/run.sh co2_off <folder>` and `run.sh co2_lp <folder>`, then `show_case.py`.

| | 0 EUR/t | 100 EUR/t |
|---|---|---|
| Objective of the solve | 3 473 806 EUR | 3 759 315 EUR (+285 508) |
| CO2 cost of the project in the case | none | none; right: 285 508 EUR a year |
| CO2 cost of the comparison site in the case | none | none; right: its own tonnes x 100 |
| NPV | 1 653 691 EUR | 1 653 691 EUR |

Second route: 2 855.08 t (output x factor, by hand) x 100 EUR/t = 285 508 EUR.

**Who sees it.** Anyone who types a CO2 price in Solver Settings on a site that burns fuel. The new plant saves fuel, so its NPV is too low. No template ships with this price.

**Line at fault.** `services/results/finance_case.py` reads only the CO2 price of the commercial settings (`commercial.co2_price`), which itself covers purchases and grid power, not fuel burnt on site. `cfg.co2_price` and `co2_price_per_period` are read nowhere in it.

**Fix and test.** Owner choice, see `e1-handoff.md`. The design note `.scratch/project-workflow/commercial-finance.md` already lists the three places for one price; this is the wrong figure it causes. Test: the case above.
