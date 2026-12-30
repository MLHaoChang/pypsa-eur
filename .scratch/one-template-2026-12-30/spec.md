# One template per kind of site (TEMPLATE-MERGE-1)

Owner's rule: one choice per kind of site; growth over the years is an input; the reliability goal holds in every stage; front end and back end are merged, and nothing that only one of two versions covers today is lost.

## Target

| Today | Then |
|---|---|
| `eh_datacenter`, `eh_datacenter_staged` | Data centre |
| `eh_h2_hub`, `eh_h2_hub_staged`, `eh_ammonia_staged` | Hydrogen and ammonia hub (product: hydrogen, ammonia or both) |
| `eh_microgrid`, `eh_microgrid_staged` | Island microgrid |
| `eh_concentrator_staged` | Mining concentrator |
| `eh_ipp_hybrid` | Wind and solar with battery |
| `eh_site` | Your own site |

Inputs: load at the start and at the end, first year, years to plan, number of stages (1 = all built at once), grid connection per stage, reliability goal. The owner's example: 100 to 1,000 MW over 20 years. Existing projects keep opening as they are; no repair code (OLD-PROJECTS-1).

## What only one version covers (read on master 87926ac9; paths under `pypsa-gui/backend/`, `~` = approximate line)

| What | One stage | Several stages | Where |
|---|---|---|---|
| Integrated design | yes | refused | services/integrated_design/engine.py:514, reliability.py:317 |
| Island study, fuel, grid-readiness island rows | yes | refused | services/solver/island.py:170-200, 1140; services/adequacy/grid_readiness.py:2718 |
| AC load flow | yes | refused with stages | services/validation_service.py:401-412 (issue 43 rests half built) |
| Apply a point of the cost and reliability curve | yes | refused | services/adequacy/front_runner.py:343-348 |
| Sizing loop, contingency dispatch, linked periods, rolling horizon | yes | one period or refused | sizing_loop_runner.py:504, solver/contingency_dispatch.py:144, solver/linked_periods.py:128, validation_service.py:1068 |
| Coupling and margin loops | one year | judge the average over the years | coupling_loop_runner.py:833, margin_loop_runner.py:1074 |
| Losses of import and transformer (data centre) | modelled | set to 1.0 | project_templates/eh_templates.py:1286 |
| Investment case rules and chapter (data centre) | missing | yes | services/run_profiles.py:795-853 |
| IT load can be changed | yes | read-only | frontend/src/pages/hubDesign/dcLoadForm.ts:153, 207 |
| Verdict per stage | n/a | yes | services/adequacy/eh_study.py:925-977 |
| Fuel cell, CCGT and gas turbine candidates (data centre) | yes | removed | eh_templates.py:1137-1142, 1281 |

`is_multi_period` and `has_stages` (services/period_utils.py:35-54) are used unevenly, so "one stage" must not simply become a network with one period before the guards are changed.

## Parallel paths to merge

Builders and stagers (eh_templates.py ~1185-1324, eh_staged_hubs.py ~140-240, eh_site.py:473), planning years (eh_templates.py:1050-1102), finance builders, island configuration, run profiles and their levers (run_profiles.py:909-916, 1362), registries keyed by template id, two hydrogen business cases, tiles and forms in the front end.

## Limits that stop the owner's example

3 stages; IT load fixed at 12/24/36 MW; connection 55 MW; grid source 500 MW; transformer 80 MW; new gensets 40 and batteries 30 MW per stage; fuel cell 20 MW; own site up to 500 MW per stage. Priced transformers end at 40 MVA.

Not read: `smoke/`, period support inside the Monte Carlo and ranking engines, report builders, tests.

## Pictures and start pages

`pictures/realistic` and `pictures/drawn`, both made by us (`pictures/source`; sky and ground from Poly Haven, CC0). The hospital carries an H, not a red cross. Design: start page, choice of site, growth form.

## Owner's answers, 30 December

- Pictures: the realistic ones (TEMPLATE-PICTURES-2).
- Time: plan and build after the usage reset of 4 January, right after the five faults that can show a false pass (TEMPLATE-MERGE-2).
- Design (DESIGN-NEXT-1): one start page (projects with picture and state, one way to start), red only for actions, plain words instead of program words, a calmer Expert view. The start page comes with this package; the other three with "clear way through".

## All templates, and a template is a starting point (TEMPLATE-MERGE-3)

The data centre is only the example. Binding for the plan:

1. **One calculation path for every template**, including the concentrator, wind and solar with battery, and your own site, which have no twin. A template is data (equipment, load, prices, goal, defaults), not its own code. The builders, stages, finance, island settings and run settings above become shared code that reads this data. A branch on a template id in a calculation needs a written reason.
2. **Every study works for every template**, with one stage or several. Where a study makes no sense for a site, the app says why.
3. **Everything a template sets can be changed**: load and profile, years and stages, grid connection, equipment and sizes, prices, failure data, goal and limits. No read-only template value (today: the staged data centre's IT load).
4. **It can be extended**: add equipment or a load the template does not have (for example hydrogen at a data centre), and switch studies on or off. Added items count in sizing, reliability, load flow, cost and compliance like the template's own.
5. **Defaults are marked** as template values until the user changes them (SOURCE-FLAG-1), and one value can be set back to its default.

Acceptance: a test over all templates runs the same chain with 1 stage and with several, changes one value of each group in point 3, adds one item from outside the template, and checks that every later step uses it.

## Realistic calculation, any years, any growth (GROWTH-PATH-1)

1. **Back end: realism before simplicity**, for every template. Simplify only where data is missing or the chain would pass 24 hours (ACCURACY-FIRST-1, RUNTIME-24H-1), and say so in the result.
2. **Front end: Guided and Expert for every template**, on the same calculation and the same data. Guided asks the few questions that matter; Expert opens all of them. Switching never changes a value.
3. **Years:** any number of expansion years, freely chosen, up to 2060 (for example 2027, 2030, 2035, 2040, 2045, 2050). Today: at most 3 (`eh_templates.py:977`, `eh_site.py:164`), 2025 to 2060. The cap goes; a run that would take over 24 hours is announced before it starts.
4. **Load between two expansion years**, chosen per interval and per load:
   - stays the same, then jumps;
   - grows evenly to the next year's value;
   - grows by a percentage a year;
   - own value for each year (typed or uploaded).
5. **Growth inside a stage must count.** Today a stage's load is flat at its first year's value (`services/solver/load_growth.py`: the factor belongs to the period's start; templates never interpolate, `eh_templates.py:965-974`). With growth, the last year before the next expansion is the hardest one. So:
   - equipment and grid connection of a stage are sized for the highest load before the next stage;
   - the reliability goal, load flow and grid compliance are checked in that hardest year of each stage, and the result names the year;
   - energy, fuel, CO2 and cost follow the load of every year, not the first year times the number of years.
   Falling loads work too: the hardest year is then the first. Ageing of batteries and solar and the growth of the load meet in the same year, so the check uses both values of that year.
6. Any single year between the expansion years can be run on its own on the design as built by then.

Acceptance: a load growing evenly from 250 to 450 MW between 2030 and 2035 is served in 2034; a design sized only for 2030's load is shown as missing the goal. "Stays the same" gives today's figures exactly.
