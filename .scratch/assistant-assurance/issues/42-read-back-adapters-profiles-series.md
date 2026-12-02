<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Read-back adapters: profile and series generation tools

Status: ready-for-agent
Model: claude-sonnet-5-5
Review: GK B
Blocked by: none
Size: L
Type: task
Source: issue 11 S2 (GK B (77) S2.4: read-back adapters for more tool families are follow-up tickets)

## What is left

These 21 effectful tools map to `unverified` in `harness/effect_map.py`: nothing independent reads back their effect, so their `_outcome` reads "unverified" ("done, not checked"), and the late return of a task step that used one is no reconciliation evidence. For each tool, or a group that shares a store, add an adapter that reads the saved state after the call and compares it with what was requested. Then move the tool's row to the stronger postcondition (in its fragment's `EFFECTS`, or in `effect_map.ADAPTERS` for a monolith tool). Each moved tool also needs a test where a successful return with a wrong read-back is not completed (A3.6).

`python -m harness.effect_map` prints the current table.

Tools: `apply_default_series`, `apply_generated_profile`, `apply_generated_profiles`, `confirm_unrecorded_series`, `delete_timeseries`, `generate_availability_profile`, `generate_exemplary_timeseries`, `generate_load_profile`, `generate_renewable_profile`, `generate_series_profile`, `import_library_series`, `pending_profile_from_current`, `preview_default_series`, `refine_generated_profile`, `set_active_profile`, `upload_generator_profile`, `upload_link_profile`, `upload_load_profile`, `upload_load_profiles_file`, `upload_series_file`, `upload_timeseries`.
