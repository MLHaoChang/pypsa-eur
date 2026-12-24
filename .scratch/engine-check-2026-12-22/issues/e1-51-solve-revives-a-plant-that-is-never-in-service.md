<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E1-51 A run with periods uses a plant that is never in service

Status: closed, same fault as E1-47 and built there; E1-47's tests must cover both cases below
Rank: A proposed, GK A decides
Found by: second-pass reviewer (18), on master, 2026-12-24

`services/solver/assumptions.py`, step 6 "Multi-period activity guard", moves the build year of every asset that is active in no period to the first period. It is meant for a build year left at 0. It also takes a typed one: a plant built in 2050 with periods 2030 and 2040, or built in 1990 with 30 years of life and the first period 2030, then runs in every period.

Reported numbers (8 MW load, 10 MW plant at 1, bought power at 50): the run costs 48; PyPSA alone gives 2,400 for the 2050 plant, which it does not use. The run check says "Asset will never be built" or "already retired in every period" for the same plant, and the reliability code reads it as absent. The only trace is one line in the run log.

**Do**
1. Rebase only a build year that is 0 or empty. A typed year holds: the plant stays out, in the solve as in the run check, the costs and the reliability code. One rule for "in service in this period", shared with E1-49, not a second one.
2. The step also stretches a short lifetime to cover the horizon. Say for which assets that still happens, and that a typed lifetime is not stretched.
3. The run says by name which plants it left out and why, on the page, not only in the log.
4. Stored plans with such a plant read out of date (solve rules).

**Tests:** both cases above by hand; build year 0 as today; a plant in service in one of two periods unchanged; all templates before and after.
