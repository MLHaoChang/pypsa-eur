# The optimiser sizes the battery on 25-year cells; the investment case replaces them every 6 years

Status: done (#3213); merged 2026-12-25, checked against master 2026-12-30
Severity: major
Area: IPP and investment (e2e walkthrough 2026-12-22)

## What I saw

The IPP template sizes 32.24 MW / 64.5 MWh. The LP annuitises the cells over 25 years (about 63.0 k€/MW a year); the case reads 666 cycles a year, sets the cell life to 6 years (`services/finance/degradation.py`) and re-buys them in 2035, 2041, 2047 and 2053 (cell replacements with inverters: PV € 29.4 m). At a 6-year life the LP cost would be about 110.8 k€/MW a year. Real solves: base NPV € 12.89 m; capex +15 % drops the battery to 0 MW and the NPV RISES to € 16.13 m; the base wind and PV without a battery is worth € 28.75 m. So the recommended battery costs the project about € 16 m. No caveat on the Investment case says so. This is the cause of finance-2 06.

## Suggested fix

Options: feed the cycling life back into the LP annuity (one iteration); or, first, a caveat naming both lives and the replacement years. Repro: `../repro/rev-a/test_tornado_life.py.txt`. Engine and owner call.
