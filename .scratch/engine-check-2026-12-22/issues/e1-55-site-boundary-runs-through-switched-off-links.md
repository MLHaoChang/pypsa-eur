<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E1-55 The site's meter boundary runs through switched-off links

Status: ready-for-agent (session_01G7qCunhfVJssgNSWeBDojd, after E1-48)
Rank: A (GK A)
Found by: the builder of E1-47 and E1-48, for the hourly carbon-free target, 2026-12-24; the wider reach by the coordinator

`services/commercial/lp_bindings.py`, `_meter_sides`, decides which buses are behind the site's meter. It walks over every link, line and transformer and never asks whether the part is in service.

Coordinator's repeat on master 4f40cbb7: grid - import link - `site` - `feeder` (switched off) - `far`, and a second link grid - `site` (switched off).

| | Given | Right |
|---|---|---|
| Buses behind the meter | `site`, `far` | `site` |
| Connections past the meter | `grid` | none |

**What reads it**
- The hourly carbon-free target and its reported score: demand on `far` counts as the site's, so the solve buys more clean supply than needed, or finds no plan.
- `site_generators` and the generation of site converters: plant on `far` counts as on-site (settlement inputs, export split, preflight).
- `meter_bypass_buses`, `commercial/binding.py`, `commercial/preflight.py`: a switched-off link to the grid reads as a connection past the meter.

**Do**
1. `_meter_sides` leaves out what is out of service. Period by period where the parts have build years and lifetimes: a link that is in service from 2030 joins its buses from 2030.
2. Check in the same change whether switched-off loads and generators behind the meter are counted (`cfe_score.definition`, `_load_mw`): not checked by the coordinator.
3. Reuse the in-service test of E1-47/E1-48, no second one.
4. Stored results this can reach read out of date, no others. Engine revision number from the merge lead.
5. All templates before and after, with the names of those that change.

**Tests:** the table above; the target on a site with a switched-off feeder gives the same plan as the site without that feeder; the reported score equals the target's own count; a feeder that comes into service in the second period; a site without switched-off parts unchanged.
