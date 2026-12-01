<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Read-back adapters: campus and gridspine tools

Status: ready-for-agent
Model: claude-sonnet-5-5
Review: GK B
Blocked by: none
Size: L
Type: task
Source: issue 11 S2 (GK B (77) S2.4: read-back adapters for more tool families are follow-up tickets)

## What is left

These 36 effectful tools map to `unverified` in `harness/effect_map.py`: nothing independent reads back their effect, so their `_outcome` reads "unverified" ("done, not checked"), and the late return of a task step that used one is no reconciliation evidence. For each tool, or a group that shares a store, add an adapter that reads the saved state after the call and compares it with what was requested. Then move the tool's row to the stronger postcondition (in its fragment's `EFFECTS`, or in `effect_map.ADAPTERS` for a monolith tool). Each moved tool also needs a test where a successful return with a wrong read-back is not completed (A3.6).

`python -m harness.effect_map` prints the current table.

Tools: `campus_apply_gfm_settings`, `campus_apply_island_cuts`, `campus_cancel_island_cuts`, `campus_cancel_milp`, `campus_clear_island_cuts`, `campus_confirm_grid_code_limit`, `campus_delete_grid_code_document`, `campus_delete_grid_code_draft`, `campus_delete_published_grid_code`, `campus_draft_campus`, `campus_extract_grid_code`, `campus_new_grid_code_draft`, `campus_publish_grid_code`, `campus_recommend_gfm_settings`, `campus_remove_island_cut`, `campus_reset_grid_limit`, `campus_reset_library`, `campus_run_island_study`, `campus_run_study`, `campus_save_campus`, `campus_save_grid_code_draft`, `campus_set_grid_limit`, `campus_set_island_config`, `campus_set_library`, `campus_start_milp`, `campus_upload_grid_code_document`, `gridspine_assess_connection`, `gridspine_compute_capacity`, `gridspine_create_study`, `gridspine_edit_template_param`, `gridspine_export_handoff_bundle`, `gridspine_run_pipeline`, `gridspine_set_dispatch_source`, `gridspine_update_config`, `gridspine_upload_external_dispatch`, `gridspine_upload_readback`.
