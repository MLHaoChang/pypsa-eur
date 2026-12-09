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

A third reader, `services/campus_island_tuning.py` (`apply_settings`, `card_readback`, the DC 12b file), writes a recommended setting into the sidecar entry named by a campus unit's `pypsa_name` and into that one unit's island block. With split units it would update the shared sidecar entry and only one of the split blocks. It is not reachable with a layout today: a recommendation comes from a campus run's island tables, which refuse a shared `pypsa_name`. A recommendation stored before a redraft with a layout names units that no longer exist, and `apply_settings` already refuses a unit with no island block (GK A (48), #2474).

## Wanted

- `island_hourly` gives a split unit its share of the lumped element's island rows (scaled by `pypsa_share`), so the per-unit table sums back to the lumped one.
- `refresh_ratings` re-drafts with the project's layout (as `planned_draft` does) and maps units by campus id, so a split unit's share-sized rating is refreshed, never overwritten with the lumped rating.
- `campus_island_tuning.apply_settings` writes a setting to every split unit of the element and its one sidecar entry, or refuses a shared `pypsa_name` like the other two readers (`unit_id_by_pypsa_name`).
- Tests: Σ over a split element's units equals the lumped row at every hour, read from the network; a refresh after a re-solve changes each split unit by its share; the refusal is gone for both readers.

## Out of scope

The rest of DC 14 (S3 readers, S4 surfaces).
