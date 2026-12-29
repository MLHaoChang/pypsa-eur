<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# The front's CO2 cap is too loose on a staged network solved with multi-investment off

Status: done (branch `claude/front-co2-cap-once`, rank A)

`services/adequacy/front.apply_co2_cap` sets each period's cap to the yearly limit × the period's years. With multi-investment off, PyPSA counts a period's tonnes once, not `years` times, so the cap allows `years` times the limit: 10 times on two 10-year periods. Found by GK A on PR #3060; older than that PR.

The price on the cap is right since that PR (`_period_shadow_factor` is 1 there, `test_a_solve_without_multi_investment_prices_the_cap_once`). A fix needs the solve's setting in `apply_co2_cap`, which sees only the network. The CO2 limit goal (`services/solver/co2_cap.py`) is not affected: with multi-investment off it writes one row over the horizon.

**Done:** `apply_co2_cap` takes the solve's settings and counts each period once when multi-investment is off, with the CO2 limit goal's own `row_scale` / `year_fraction`. Hand point with a limit of 219,000 t/yr: 438,000 t/yr before, 219,000 after, still 80 EUR/t. With multi-investment on nothing moves.
