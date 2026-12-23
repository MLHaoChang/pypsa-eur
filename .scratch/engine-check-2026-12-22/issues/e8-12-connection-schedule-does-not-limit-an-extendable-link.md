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
