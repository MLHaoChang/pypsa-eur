# Readers of the solved size (E8-28, E8-29)

The rule (`copt.solved_capacity`): a fixed asset counts at its own size, an asset a solve sizes at its solved size, 0 included.

## services/adequacy

| Place | Result |
|---|---|
| `copt.solved_capacity` and all that call it: COPT, Monte Carlo, storage, `activity`, `link_supply` and `eh_stages` (links), `rbd`, `stress_bundle` | fixed |
| `activity.vintage_breakdown` | fixed: compared with the size the row counts at |
| `critical_feeders._supplied_buses`, `own_units` | fixed: took the larger of both sizes |
| `eh_report._p_nom` | fixed |
| `eh_report.sized_assets` | fixed: no size, not 0, after an edit |
| `redundancy._finite_base_mw` | fixed |
| `mc_loop_runner._installed` | fixed, with its word |
| `dc_backup.fleet_mw` | fixed |
| `scr_gate._rating` | right already; an edited asset now reads "not sized yet" |
| `sweep.freeze_capacities` (B/C sweep, islanding test, fixed sizes from the capacity run) | fixed: refuses an asset whose solved size an edit took away; it held it at 0 |
| `island_survival.fix_design` | fixed: the same |
| `front_runner.apply_front_point` | fixed: a refused apply puts the solved size back too |
| `rbd` lines and transformers, `archetypes`, `process_loss._usable_inventory`, `grid_readiness._unit_rating`, `dtc` (built after islanding) | right already: read the solved size only where a solve sizes the asset |
| `process_loss._with_capacity` | right for a fixed asset; one a solve declined still counts as a path when its nameplate is above 0 (not changed here) |
| `report.reserve_margin_payload` | right already: runs at the end of the solve |
| `portfolio.network_fingerprint` | right already: hashes both sizes, so any edit shows |
| `engine_revision._whole_mw` | right already: two different sizes count as "not whole", the cautious side |
| `dtc._plan_is_nameplate`, `dc_backup` (writes both) | right already |

## Outside the reliability code (listed only)

These read `*_nom_opt` for fixed assets as well: `commercial/connection.py`, `billing.py`, `gap.py`, `cost_rows.py`; `results/lcoh.py`, `load_frames.py`, `cost_breakdown.py`, `lcoa.py`, `reserves.py`, `asset_economics.py`, `curtailment.py`, `lcoe_caveat.py`, `finance_case.py`, `load_shape.py`, `physical_quantities.py`; `business_case/linked_outputs.py`; `economics.py`; `asset_results/compute.py`; `compare/*`.
After a joint edit of a size they now find 0, as after a single edit; before, the old size.

Checked for GK A2's condition 5: a small network solved, then the size limit of an asset the solve sized edited.
All 114 GET routes without path parameters whose name has to do with results, costs, assets, studies or reports
were read before and after. None shows a cost or a size of 0 after the edit: the results routes serve the solve's
own copy, and the workbook answers "Out of date". What changed: the screening and the failure modes (with the
warning), the Monte Carlo asset list, the asset list's order, and the business-case options, which lose that run's
outputs. Not covered: routes for one asset, and a network with a connection or supply contract. Their size
readers were traced by reading the code: the routes reach them only through the same solve-time copy.
