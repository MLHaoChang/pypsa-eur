# Builder: reliability, equipment prices (E4-12, E4-18/24/31, E5-31..34, E4-08)

Session session_01G7qCuk3U2uW1Dzu6ubSdNa. State of 31 December 2026, 10:45Z. This session has ended. Redundancy, E4-08, E5-32, E5-33 and the price rows have no builder: they are free to take.

## Tasks and PRs
| Task | Branch and head | State |
|---|---|---|
| #3473, E4-12 missing or short repair time | PR `claude/missing-repair-time` d211b0c6b38089088d68e509210e5b1033e1861c; join `claude/missing-repair-time-join` ff08491fcaf183ba03c57e01490cce44f0d79c0a | handed over to session_01G7qCumjQPuYBmqU5XYFJC2 |
| Redundancy options, E4-18/24/31 | `claude/redundancy-spares` 758b8e6a83b2d5a86cbd0ba46338e0ebc9379c94, no PR | unfinished, on hold |
| #3336 standing boards | `claude/standing-boards` | not mine any more: other sessions push to it. Head 2e26931e290ac2fadf8ad286e5d577c9d8b68fe4, UX OK on it |

On master from this session: #3117 #3127 #3202 #3275 #3325 #3185 #3357 #3409 #3410 #3334 #3433 #3466.

## #3473: what the join holds
d211b0c6 joined with master up to batch 84 (d36f462a82). Code that came with master took the entered outage share; these places now use the drawn one (`Transition.q`) and must keep it: `mc._unit_chain`, `rare_outages` (`_share_out`, `_start_shares`, `_together`, `_out_of_time`, `serving_chance`), `joint_outages._chain`, `plant_chain.law_at`. Figures that draw nothing keep the entered share (`table_law`, `simulated=False`).

Results with HiGHS 1.16.1: 276 of 277 backend test files pass at ac5f8fe1f4, the last one (`test_adequacy_battery_order.py`) at ff08491fca; `smoke/template_parity_fixture.py` passes; 34 of 34 `tests/run_qa_drivers.py` pass. Nine templates (`tests/template_figures.py study`, 400 draws, seed 1) on the earlier join with 919ebc2c3f: every figure equal to master.

Left: join after #3314 #3328 #3331 and #3656 (it replaces #3636, which replaced #3295; the old #3295 clashed with the join in nine files), nine templates and prepush on that head, PR text, then GK A2 and the second pass READ the joined part, UX and Security renew. Draft of the PR text: `u6ubSdNa/pr-3473-body-draft.md`; its base ref, `@@STAT@@`, `@@CHECKS@@` and the nine-template sentence are to be filled in, and that the MC tab and sizing loops refuse a missing repair time on the grid side too (E4-13).

## Redundancy: done and left
Done: spares stand at the site's largest electrical load; a spare conversion brings power to the site; equal cost is a tie and no redundancy wins it; options that don't apply say why; switched-off loads are not supplied, and a solve that counted them reads out of date (`loads_switched_off` in `solver/solve_rules.py`). Tests: `test_redundancy_*.py`, `test_loads_off_solve_rule.py`, `test_energy_hub_redundancy.py`. Its last master is of 25 December.

Left:
1. Merge master.
2. Two rules in `services/adequacy/study_rules.py`: `redundancy_spares_on_site_bus` ("Spare units are now placed on the site's electrical bus. Run the study again.", for records whose redundancy stage ran), and one for switched-off loads.
3. Own cost table for `REDUNDANCY_PACK_VERSION` (`redundancy.py`).
4. Nine templates before/after, solved as the app does it. Old figures are out of date (master's microgrid costs moved). Then: concentrator picked `n1_generation`, now the base; hydrogen hub and ammonia "not applicable" instead of failed.
5. Mutants on the new solver code, dark picture of the table, asks to GK A2, second pass, UX.

Scripts in `u6ubSdNa/`: `redundancy_table.py <out.json> [templates]` gives the option table (it solves without the project's own settings, so staged templates need them added); `redundancy_picture.cjs` is the dark picture and needs a small page that shows the panel at `:5199/shot.html`.

To say in the PR: no cost note for free supply behind an EXISTING conversion link; a fixed unit with `p_nom_mod` rounds up; labels stand in both py and tsx; the direction in the test fixture `conv` was swapped; `_select_conversion_link` is removed. Known: `.scratch/redundancy-spares/issues/01-rounding-selects-a-spare.md`.

## Not started (short plan to GK A2 first)
- **E4-08**, critical load behind cooling: count it (COOLING-CRIT-1), data centre 48.3 -> about 64 h/yr; test 64.0 by enumeration, no fixed 75 %. #3353 and #3359 already count marked cooling at the source bus: check what is left. A feeder keeps its own bus's load; without an island file take the tagged bus and say so; name the counted loads; say that cooling's own feeder is not in the diagram.
- **E5-32** country packs, **E5-33** sourced gas and diesel price: each its own PR.
- **220 kV bay price:** 716,300 EUR, literature, range 610,300-850,000; 110/132 kV stays 343,600, range 276,400-730,000. Moves: staged ammonia 7,044,000 -> 8,476,600; staged hydrogen hub 8,074,800 -> 9,507,400; hydrogen hub 7,044,000 -> 8,476,600. `i_rated_ka` 3.15 needs a source or the mark "assumed". Check against #3256 (bay prices, head c40c06d6c93ce115b544417f19d97cb66ec8d894) first.
- **Engine and fuel store rows**, after #3224's pack (open, head d82df88950985aa3f9e49b067be529c923ae0859). A new pack date comes after 2026-12-26. EUR/kW: diesel up to 2 MW 458; 2-5 MW 458 assumed (to 633); from 5 MW 633 assumed (458-823); two fuels from 5 MW 655 assumed (592-823); gas 633, below 2 MW assumed. The 5 MW limit is finance's assumption. Liquid fuel: FOM 8,349 EUR/MW/a, VOM 8.01, 25 years, efficiency 0.46 assumed; 3 MW diesels keep 0.35. Store 1,210 EUR/m3 assumed (1,000-2,630), 25 years and 2 %/year assumed. The diesel running cost of 260 already includes VOM.
- **E5-34 follow-ups:** `.scratch/genset-efficiency/issues/01-follow-up-of-e5-34.md`. O&M guide: say "Marginal cost", and warn against entering upkeep twice.
- `owner_assets_digest`: read columns once (0.8 s with 500 + 500 unowned assets).

Sources for the prices: `u6ubSdNa-prices.md`. When a pack changes: `u6ubSdNa/regenerate_template_json.py` (run in `pypsa-gui/backend`) and `u6ubSdNa/tariff_pins.py <old> <new>` (run in the root).

## Waits and files
Order: #3473 (its new session), redundancy, then E5-32, E5-33, price rows, E4-08. Findings not on GitHub: none. Unpublished: nothing else (the local branch `claude/spare-conversion-direction` is an old copy of two redundancy commits). Files only I should change: none.
