<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E4 — Reliability engines

State: the figures a user acts on are recomputed, except those under "Not checked". Two sessions: E4-01 to 04 on master 05ac647b, the rest on 5e64adbe. Loops belong to E8.

Paths are under `pypsa-gui/backend/services/adequacy/`. Evidence: `repro/e4/`, run from `pypsa-gui/backend` with that folder and the repo root on `PYTHONPATH`.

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
| RTS-79, RBTS LOLE and EENS, COPT and Monte Carlo | h, MWh | | `copt.py`, `mc.py`; `tests/test_adequacy_benchmarks.py` | published: 9.39 h, 1,176 MWh; 1.0919 h, 9.86 MWh | right: 9.394 h, 1,176.3 MWh; 1.0916 h, 9.861 MWh; Monte Carlo inside its band. The four tests ran and pass |
| Outage rate, repair time, events per year | 1/yr | 8760 q / MTTR | `occurrence.py`, `copt.py` | | read |
| Criticality, severity | EUR/yr, EUR | dEUE x VOLL / years; / events | `copt.py` `attribute_criticality` | | read |
| Mixed, netted and per-period units in COPT | | | `copt.py` `mixture_hourly`, `screening_analysis` | | read |
| Common cause (beta factor), diagram | | own at (1 - b)L, shared at b x mean L | `common_cause.py` | 60 random 4-unit cases, every state | right (2e-16). With unequal members the mean rate shifts each member's total; stated in the code |
| Maintenance windows in the Monte Carlo | h | unit out in the window's hours | `ram_inputs.py:780` | closed form; full-year axis | full year right; representative week **wrong, E4-10**. Overlap and placement: read |
| Portfolio credit | MW | last in, against the base LOLE | `portfolio.py`, `elcc.py` | 4 fleets of 6 units, wind and solar, every state | right: 22.40, 22.02, 21.09, 22.31 for 22.64, 21.91, 21.05, 21.99 MW (0.1 MW tolerance). Single-asset search: E8-36. "Last in" is stated |
| Availability, k of n, by count and by MW | | closed form | `rbd.py` | 250 random trees, every state | right (8e-16). Standby: existing test against the null space, read |
| MTBF, MTTR, MDT, operational availability | h | frequency and duration | `ram.py` | the same 250 trees; Ao by hand | right (2e-4 relative). Below 1 h repair: E4-12 |
| Diagram built from the network: availability, downtime h/yr | h/yr | import, gensets, fuel, feeders | `rbd.py` `template_rbd`, `bop.py` | every state of the shipped data centre | arithmetic right (48.28 h); **input wrong, E4-07, E4-08** |
| Minimal cut sets, single points of failure, cut order | | top-down expansion | `fmeca.py` | 250 random trees, every state | right, no mismatch, truncation flag included |
| Criticality | EUR/yr | (A with the element perfect - A) x 8,760 x peak x VOLL | `fmeca.py` | same | right (1e-7 EUR); named as an upper bound |
| Occurrence, severity in the FMECA | 1/yr, EUR | failure rate while up; criticality / occurrence | `fmeca.py` `_occurrence` | read | definition differs from the COPT table, which counts events per calendar year (factor 1 - q). D, unstated |
| Hours and MWh behind critical feeders | h, MWh | product of the feeders' rates | `critical_feeders.py` | every state; solve; Monte Carlo | right when each feeder carries the load, else **wrong, E4-06** |
| Battery outages in the Monte Carlo | h | power and energy x (1 - q) | `mc.py` `block_store_arrays` | on/off battery; by hand | **wrong, E4-09** |
| Two areas: import limited by the grid's own surplus | h, MWh | | `mc_zonal.py` | every state, 6 units, no storage | right: 2,797 h (2,776 to 2,819) for 2,788; 15,176 for 15,116 MWh |
| Verdict of a staged plan | | sum over stages against goal x years | `eh_study.py:690` | by hand | **E4-11** |
| Backup strings: number, MW, MWh, fade | | N, N+1, 2N; energy / (depth x kept share), square root of the round trip | `dc_backup.py` `size_bess` | by hand, 37.5 MW, N+1 and N | right: 9 strings, 24.68 MWh each, 4.167 h; 73.2 % kept after 15 years |
| Outage window | | highest energy in any window, within a stage | `dc_backup.py` `outage_window` | | read, right |
| Fuel autonomy | MWh | critical peak x hours / lowest efficiency, against tank size | `solver/island.py` `_fuel` | | read; two D notes below |
| Supplying Links | MW | | `link_supply.py` | | read |

**Not checked.** `ram_exchange.py`, `redundancy.py`, `process_loss.py`, `asset_health.py`, `sweep.py`, `dtc.py`, `grid_limits.py`, `solver/adequacy.py` (reserve margin): not opened. `site_peak.py`, `island_survival.py` and the proof and cost lines of `dc_backup.py`: read in part, no figure recomputed. Two areas with storage or common mode. Conversion of a rate typed per year in the asset form. The hand-offs to finance and chain feedback (E7 and E8 looked at parts).

## Findings

| # | Rank | Finding |
|---|---|---|
| [E4-01](issues/e4-01-copt-one-megawatt-grid.md) | A | The screening is wrong for units that are not whole MW |
| [E4-02](issues/e4-02-monte-carlo-float32-capacity.md) | A | The Monte Carlo counts rounding as shortfall when capacity equals load |
| [E4-03](issues/e4-03-monte-carlo-ignores-the-step-length.md) | A | At 3-hour steps a battery gets three times its energy |
| [E4-04](issues/e4-04-zero-shortfall-run-is-certified.md) | A | A run that sees no shortfall is certified, with a range of 0 to 0 |
| E4-05 | B | Stored copies show old figures unmarked (found with the fixes, #3111's branch) |
| [E4-06](issues/e4-06-feeders-without-their-rating.md) | A | Two feeders count as backups even when one cannot carry the load |
| [E4-07](issues/e4-07-diagram-counts-assets-that-are-off.md) | A | The reliability diagram counts assets that are off or closed |
| [E4-08](issues/e4-08-diagram-leaves-cooling-out.md) | A | The data-centre diagram leaves cooling out |
| [E4-09](issues/e4-09-battery-never-fails.md) | A | A battery never fails in the Monte Carlo |
| [E4-10](issues/e4-10-maintenance-on-a-representative-week.md) | A | Maintenance on a representative week is lost or counted 52 times |
| [E4-11](issues/e4-11-staged-goal-on-the-average-year.md) | A | A staged plan passes on its average year |
| [E4-12](issues/e4-12-missing-repair-time-reads-one-hour.md) | B | A missing repair time runs as one hour |

Notes, rank D, no file:

- Fuel autonomy compares the tank's size, not its level at the moment of the outage, and takes one efficiency for the full critical peak. Neither is said where the pass is shown (`solver/island.py:1771`).
- Occurrence per year has two definitions (table above).

Known, not repeated: switched-off loads count in LOLE (gridspine coherence 21; 854 h instead of 21.9 h in `repro/e4/e4_10_maintenance.py`, so more than a small gap); E7-02; E8-28; E8-36; E8-37.

## Leads from the first session, with their outcome

1. (Now E7-02.) **COPT and the study sample different fleets.** `/copt` reads the whole network on one copper plate, so on `eh_datacenter` it counts the 500 MW `grid_supply` as a unit although the import Link is 40 MW; the Monte Carlo reads the hub side with the Link as the unit. Compare the two LOLEs and what the screen says. Possible A.
2. (Now E8-36.) **ELCC of small assets.** The tolerance is at least 0.5 MW and the upper end is reported, so an asset of 0.5 MW or less with any credit reads 100 %, and a 2.5 MW unit can read up to 0.5 MW too high (`elcc.py` `default_tol_mw`, `elcc_of_removal`).
3. (Now E4-09.) **A battery never fails in the Monte Carlo.** Its outage rate shrinks power and energy instead (`mc.py` `block_store_arrays`). Compare with enumeration where the battery is essential, and where it has 2 % spare. Is it disclosed?
4. (Now E4-12.) **A typed outage rate without a repair time**, on a carrier with no library value: the Monte Carlo uses 1 h (`transition_probs`), which only the log says; preflight warns, the result and the assumption rows (`run_assumptions.py` `_outage_rows`) do not.
5. (Switched-off loads confirmed, known as gridspine coherence 21. A blank static load reads 0 and a gap in a series reads 0, both without a message; not followed further.) **Loads:** `copt.py` `fleet_and_residual` does not read a Load's `active` flag, and a NaN static `p_set` makes the whole residual NaN (`nan or 0.0` is NaN). Same pattern in `rbd.py` `_critical_peak`, which also skips load scaling (documented there).
6. (Open.) **A negative availability** is clipped to 0 when a must-take unit is netted, but not in the profile kept for its ELCC (`mc.py` `snapshot_inputs`).
7. (Open.) **Every period starts with full batteries** (`initial_soc_frac = 1`). Matters on a one-week horizon. Is it disclosed?
8. (Now E4-10.) **Maintenance windows are hours of a year**; check how `apply_windows_to_fleet` puts them on a representative week of weight 52.

## Input sources (SOURCE-FLAG-1)

Partly done. Known so far: carrier outage rates and repair times come from `occurrence.CARRIER_DEFAULTS`, each with a source text but marked "about"; `run_assumptions.py` lists those defaults, and a missing basis read as FOR, as assumptions. Common-cause beta has no default. The balance-of-plant rates carry a source text and "assumed" in the diagram's table; a missing repair time is not listed (E4-12).

## Owner's choice needed: E4-04

What may a run without any shortfall say?

1. **An upper bound from the outage data (recommended).** The top of the range comes from the closed form without storage, as DC COH 29b does for feeders. Fast, and it can still certify good designs; it is stricter for sites that rely on batteries.
2. **A statistical bound.** Three events in the number of draws, times the length of a typical outage. No new model, but most one-week studies would read "not decided" at 500 draws.
3. **Always "not decided"** when nothing was seen. Simplest and safest; very reliable designs could never be certified.

## Owner's choice needed: E4-08, which load must stay on

1. **Every load the island file marks critical (recommended).** IT and cooling for the data centre. Lower availability shown, consistent with the island study.
2. **Keep the critical bus only, and say that cooling is left out.** No figure changes; the availability stays too good.

## Owner's choice needed: E4-09, how a battery fails

1. **The whole battery fails and is repaired (recommended as default).** Like every other unit; two halves entered as two batteries fail separately.
2. **In blocks of a stated size.** Closer to a large battery of many containers; needs one more input with a source.
3. **Keep the shrinking and say so.** No figure changes; a battery outage stays invisible.

## Owner's choice needed: E4-11, when a staged plan reaches the goal

1. **Every stage must reach it (recommended).** The usual reading of hours per year; some staged plans that pass now will fail.
2. **On average, with the worst stage named beside the verdict.** No verdict changes.
