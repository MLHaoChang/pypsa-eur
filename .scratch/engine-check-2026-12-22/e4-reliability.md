<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E4 — Reliability engines

State: **incomplete.** COPT and the core of the Monte Carlo are recomputed; everything else in the inventory is open. Master 05ac647b. Loops belong to E8.

Paths are under `pypsa-gui/backend/services/adequacy/`. Evidence: `repro/e4/e4_01_to_04.py` (12 s).

## Inventory

"Wrong" and "right" mean recomputed by something other than the engine. "Read" means the code was read and looked right, which is not a check.

| Figure | Unit | Formula | Where | Recomputed with | Result |
|---|---|---|---|---|---|
| LOLE, COPT, whole-MW fleet | h per horizon | sum over hours of weight x P(capacity < load) | `copt.py` `hourly_adequacy` | enumeration, 6 x 3 MW | right (287.1 h) |
| EENS, COPT, whole-MW fleet | MWh per horizon | sum of weight x expected shortfall | same | same | right (922.2 MWh) |
| LOLE, EENS, COPT, fractional MW | | same, on a 1 MW grid | `copt_endpoint.py:86`, `eh_stages.py:1055` | enumeration; 0.1 MW grid; Monte Carlo | **wrong, E4-01** |
| LOLE, Monte Carlo | h per horizon | mean over draws of weighted short hours | `mc.py` `_simulate_blocks` | enumeration, 6 x 2.5 MW and 6 x 2.6 MW | right within its 95 % range |
| LOLE, Monte Carlo, capacity equal to load | | float32 sum, 1e-6 MW tolerance | `mc.py:811`, `:63` | float64 sum of the same paths; enumeration | **wrong, E4-02** |
| Storage in the Monte Carlo, 1 h step | MWh | greedy, no foresight | `mc.py` `_dispatch` | by hand; LP | right (8 h, 80 MWh), one case, lossless |
| Storage in the Monte Carlo, other steps | MWh | one step taken as 1 h | same | by hand; LP | **wrong at 3 h, E4-03**; 15 min not run |
| 95 % range and verdict, no shortfall seen | h | normal interval; pass if its top is within the goal | `mc.py` `_mean_ci`, `eh_study.py` `certification_verdict`, `lole_verdict.py` | closed form over 150 to 300 seeds | **wrong, E4-04** |
| 95 % range, few shortfalls seen | h | normal interval | same | | open; coverage not measured |
| RTS-79, RBTS LOLE and EENS | | | `tests/test_adequacy_benchmarks.py` | existing tests against published figures | tests read, **not run** by this check |
| Outage rate, repair time, events per year | 1/yr | 8760 q / MTTR | `occurrence.py`, `copt.py` | | read |
| Criticality, severity | EUR/yr, EUR | dEUE x VOLL / years; / events | `copt.py` `attribute_criticality` | | read |
| Mixed, netted and per-period units in COPT | | | `copt.py` `mixture_hourly`, `screening_analysis` | | read |
| Common cause (beta factor) | | own at (1 - b)L, shared at b x mean L | `common_cause.py` | | read |
| Maintenance windows, overlap, placement | h | | `maintenance.py` | | read |
| ELCC, portfolio credit | MW | last in, bisection at the base LOLE | `elcc.py`, `portfolio.py` | | read |
| RBD availability, k of n, standby | | closed form; Markov chain | `rbd.py` | | read |
| RAM: MTBF, MDT, operational availability | h | frequency and duration | `ram.py` | | read |
| Supplying Links | MW | | `link_supply.py` | | read |

**Not opened:** `mc_zonal.py`, `fmeca.py` (cut sets, occurrence, severity, detection), `bop.py`, `ram_inputs.py` beyond its function list, `ram_exchange.py`, `critical_feeders.py`, `dc_backup.py`, `island_survival.py`, `redundancy.py`, `process_loss.py`, `asset_health.py`, `sweep.py`, `dtc.py`, `site_peak.py`, `grid_limits.py`, `solver/adequacy.py` (reserve margin), and the hand-offs to finance, mix verdict and chain feedback.

## Findings

| # | Rank | Finding |
|---|---|---|
| [E4-01](issues/e4-01-copt-one-megawatt-grid.md) | A | The screening is wrong for units that are not whole MW |
| [E4-02](issues/e4-02-monte-carlo-float32-capacity.md) | A | The Monte Carlo counts rounding as shortfall when capacity equals load |
| [E4-03](issues/e4-03-monte-carlo-ignores-the-step-length.md) | A | At 3-hour steps a battery gets three times its energy |
| [E4-04](issues/e4-04-zero-shortfall-run-is-certified.md) | A | A run that sees no shortfall is certified, with a range of 0 to 0 |

## Leads from reading, none tested

1. **COPT and the study sample different fleets.** `/copt` reads the whole network on one copper plate, so on `eh_datacenter` it counts the 500 MW `grid_supply` as a unit although the import Link is 40 MW; the Monte Carlo reads the hub side with the Link as the unit. Compare the two LOLEs and what the screen says. Possible A.
2. **ELCC of small assets.** The tolerance is at least 0.5 MW and the upper end is reported, so an asset of 0.5 MW or less with any credit reads 100 %, and a 2.5 MW unit can read up to 0.5 MW too high (`elcc.py` `default_tol_mw`, `elcc_of_removal`).
3. **A battery never fails in the Monte Carlo.** Its outage rate shrinks power and energy instead (`mc.py` `block_store_arrays`). Compare with enumeration where the battery is essential, and where it has 2 % spare. Is it disclosed?
4. **A typed outage rate without a repair time**, on a carrier with no library value: the Monte Carlo uses 1 h (`transition_probs`), which only the log says; preflight warns, the result and the assumption rows (`run_assumptions.py` `_outage_rows`) do not.
5. **Loads:** `copt.py` `fleet_and_residual` does not read a Load's `active` flag, and a NaN static `p_set` makes the whole residual NaN (`nan or 0.0` is NaN). Same pattern in `rbd.py` `_critical_peak`, which also skips load scaling (documented there).
6. **A negative availability** is clipped to 0 when a must-take unit is netted, but not in the profile kept for its ELCC (`mc.py` `snapshot_inputs`).
7. **Every period starts with full batteries** (`initial_soc_frac = 1`). Matters on a one-week horizon. Is it disclosed?
8. **Maintenance windows are hours of a year**; check how `apply_windows_to_fleet` puts them on a representative week of weight 52.

## Input sources (SOURCE-FLAG-1)

Not done. Known so far: carrier outage rates and repair times come from `occurrence.CARRIER_DEFAULTS`, each with a source text but marked "about"; `run_assumptions.py` lists those defaults, and a missing basis read as FOR, as assumptions. Common-cause beta has no default.

## Owner's choice needed: E4-04

What may a run without any shortfall say?

1. **An upper bound from the outage data (recommended).** The top of the range comes from the closed form without storage, as DC COH 29b does for feeders. Fast, and it can still certify good designs; it is stricter for sites that rely on batteries.
2. **A statistical bound.** Three events in the number of draws, times the length of a typical outage. No new model, but most one-week studies would read "not decided" at 500 draws.
3. **Always "not decided"** when nothing was seen. Simplest and safest; very reliable designs could never be certified.
