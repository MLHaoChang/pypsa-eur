<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E8-12 (A): a connection schedule does not limit an extendable import link

Status: needs-triage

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
