<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 14b Island readers for a campus drafted as deployment units

Status: ready-for-agent
Review: GK A
Blocked by: 14 S2 (expanded campus net)
Confidentiality: SAGC-1. Public standards and generic engineering only.

## Problem

Since DC 14 S2, a campus drafted with a deployment-unit layout splits one project element (`it_load`, `cooling`, `offices`, `ups_battery`, `bess_new`, ...) over several campus units that share its `pypsa_name`, each with a `pypsa_share`. Two readers map one project element to one campus unit, and refuse a shared name with "not yet supported with a deployment-unit layout" (`gridspine.producers.campus.unit_id_by_pypsa_name`, GK A (48) S2 Q2 (a)):

- the island hourly tables, `services/campus_electrical_service.py` `_write_island_tables` → `services/solver/island.py` `island_hourly(unit_ids=...)`;
- `services/campus_island_cuts.py` `refresh_ratings`, which re-drafts the campus lumped and copies its ratings by `pypsa_name`.

So a project with a layout and an island sidecar cannot write the island tables or refresh ratings.

## Wanted

- `island_hourly` gives a split unit its share of the lumped element's island rows (scaled by `pypsa_share`), so the per-unit table sums back to the lumped one.
- `refresh_ratings` re-drafts with the project's layout (as `planned_draft` does) and maps units by campus id, so a split unit's share-sized rating is refreshed, never overwritten with the lumped rating.
- Tests: Σ over a split element's units equals the lumped row at every hour, read from the network; a refresh after a re-solve changes each split unit by its share; the refusal is gone for both readers.

## Out of scope

The rest of DC 14 (S3 readers, S4 surfaces).
