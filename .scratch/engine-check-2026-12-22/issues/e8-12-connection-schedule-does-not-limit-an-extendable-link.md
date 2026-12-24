<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E8-12 (A): a connection schedule does not limit an extendable import link

Status: done (#3099)

**What is wrong.** `services/adequacy/energization.py` `apply_energization` writes `p_max_pu = E / p_nom` with the entered `p_nom`. For an extendable link the solve multiplies that by the solved size, so the flow is not held to the schedule; with an entered size of 0 the link is skipped and the schedule has no effect. The docstring says "not yet supported, see slice P5c", but the user is not told.

**Numbers.** A flat 30 MW schedule on link `import`:

| link | solved size, MW | peak import, MW |
|---|---|---|
| fixed at 100 MW | 100 | 30 (right) |
| extendable, entered 0 MW | 100 | 100 |
| extendable, entered 20 MW | 100 | 100 |
| extendable, entered 60 MW | 100 | 50 = 100 x 30/60 |

**Network of the runs.** Buses `grid` and `site`; a market generator on `grid` at 60 EUR/MWh, an on-site one on `site` at 90 EUR/MWh; a 100 MW load on `site`; link `import` (`eh_role` grid_import, extendable, `p_nom_max` 100 MW, 50,000 EUR/MW a year); 24 hours weighted to a year.

The sizing loop's rounds before the transformer is fixed have the same gap; from the freeze on, the schedule is read against the fixed size (E8-01).

**Possible fix.** A row per hour in the solve, flow at most `E`, in place of the per-unit limit for an extendable link. "Links built in steps" touches the same area.

## Comments

Plan, 22 December 2026: one LP row per hour, the flow of the link plus the flows of its per-period steps (`<link>@<year>`, `vintage_service.apply_vintage_bounds`) at most `E`. `p_max_pu` stays as entered for a link that is extendable or has per-period bounds. A fixed link keeps the `p_max_pu` path.

The gatekeeper's GO (22 December 2026), with conditions:

1. Every reader after the solve that takes size x `p_max_pu` takes the smaller of the two limits: reliability simulation and table (import capacity), link sweep, reserve margin, campus draft and grid study, headroom and import KPIs, dual readers. Test for the reliability import: 30 MW schedule, larger solved size, never above 30 MW.
2. Say what the schedule does to reverse flow (`p_min_pu` below 0); a test shows it unchanged.
3. Fixed links: results bit for bit as before. A link is limited once, never by the row and `p_max_pu` at different values.
4. Each solve outside the chain has its own test; a guard or list shows no solve call is missing.
5. `E` in the row is in the unit of the flow, also under objective or unit scaling.

The gatekeeper on the steps (22 December 2026): agreed, the row limits the sum of the parent and its active steps. Conditions 1 to 8 apply to the sum too: a reader after the solve that takes parent and steps one by one holds them together to `E`, and `E` is counted once. A project without per-period bounds gives the same rows as without this addition. The PR goes to GK A2 (9).

Built, 22 December 2026:

- Two solves fix the solved sizes on a copy and so lost the schedule: the binary unit-commitment check (`process_uc._solve_window`, 100 MW against a 30 MW schedule) and the island check of a link with size limits per period (`island_survival`, 80 MW). Both now add the row.
- `site-import/1` (hours at the import limit) takes the smaller of the two limits, for a fixed link too. It counted no hour at the limit before.
- The reliability import, reserve margin, curtailment and finance case already took the smaller limit (`capped_mw`); a test now covers the reliability import of a sized link.
- `test_every_solve_call_of_the_app_is_listed` lists every solve call and fails on a new one.

Left as they are, for the gatekeeper: `flow_service._import_limits` reads the entered size, and the flow shows the schedule beside it; `load_shape` flags against the capacity alone, as its note says; `plausibility._links` checks a looser limit, so it raises no false finding; `rbd` credits a grid import at its full size, with a schedule or without, for a fixed link too; `pcs_statcom._check` bounds the reach from above.

The gatekeeper's rulings, GK A2 (10), 22 December 2026 (services diff read in part, not a review):

- RBD: cap at the schedule. #3080 does it per period for a staged project (`rbd._PeriodView._energized`); extend that one function to the flat axis, no second cap. PR 2 merges after #3080. Staged projects keep the least per period. Data centre template: 0.994487 as shipped and, wrongly, with a 1 MW schedule; 0.879769 with a 1 MW link, which the 1 MW schedule must give. Also tested: a flat project without a schedule byte-equal; a sized link solved above the schedule. The PR body names the changed result for fixed links.
- `load_shape` takes the smaller limit, one shared limit per hour with site-import; changed flags named in the body; UX sees the basis sentence. Test: both views give the same hours, with a 30 MW schedule under a larger size and with a `p_max_pu` series.
- `plausibility._links` takes it, parent and steps together. A schedule edited after the solve must not read as a solver error. Killing test: 40 MW on a 30 MW schedule and a 100 MW size is found.
- `flow_service._import_limits`, `pcs_statcom._check`, `profile_gen._bus_sink_mw`: leave. The body lists every reader with "takes it" or the reason.
- Own issue, rank A, to file: the diagram ignores `p_max_pu`. Import closed (`p_max_pu` 0) still reads 0.994487; without the link 0.879775. The shipped microgrids give the same figure with and without their closed tie.

Built after the rulings, 22 December 2026:

- RBD: `_PeriodView` takes the schedule on a flat network too, in the mix, the RAM stage and the FMECA alike (gridspine-coherence 25). A 1 MW schedule on the data centre template gives 0.879769, as a 1 MW link does. `template_rbd` without a period keeps the units out of service on a flat network, as before.
- `load_shape` and `site-import/1` share `load_shape.import_limit`; the tab's basis sentence names the limit that holds in the week shown.
- `plausibility._links` takes the schedule. The route passes whether the inputs are known to be unchanged since the solve; if that is not known, the schedule reads as not evaluated. A staged link the solve sizes is held to the schedule alone, as its size per period is not covered.
- The shadow price of a link in steps equals a fixed link's: the row's dual goes on the link alone.
- The own issue on `p_max_pu` is E8-13.
- `cfe_constraint.max_matched_mwh`, the bound on the carbon-free energy a project can match, takes the schedule too, for a fixed link as well.
- Records from before: the RAM stage and the mix comparison of a project with one period and a schedule read as out of date, with the app update as the reason. New ones carry the mark `connection_schedule`. A project without a schedule keeps its records.
- The peak check and the readiness facts read the entered size of a sized link, with or without a schedule: E8-15.
