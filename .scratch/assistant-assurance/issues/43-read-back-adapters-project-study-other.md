<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Read-back adapters: project, library, study and other tools

Status: done
Model: claude-sonnet-5-5
Review: GK B
Blocked by: none
Size: L
Type: task
Source: issue 11 S2 (GK B (77) S2.4: read-back adapters for more tool families are follow-up tickets)

## What is left

These 115 effectful tools map to `unverified` in `harness/effect_map.py`: nothing independent reads back their effect, so their `_outcome` reads "unverified" ("done, not checked"), and the late return of a task step that used one is no reconciliation evidence. For each tool, or a group that shares a store, add an adapter that reads the saved state after the call and compares it with what was requested. Then move the tool's row to the stronger postcondition (in its fragment's `EFFECTS`, or in `effect_map.ADAPTERS` for a monolith tool). Each moved tool also needs a test where a successful return with a wrong read-back is not completed (A3.6).

`python -m harness.effect_map` prints the current table.

Tools: `abort_adequacy_study`, `abort_business_case`, `abort_decision_study`, `abort_investment_case`, `activate_project`, `advance_experiment`, `apply_business_case_preset`, `apply_commercial_document_values`, `apply_demand_from_excel`, `apply_document_values`, `apply_equipment_mapping`, `apply_library_reference`, `apply_project_changes`, `attach_tariff`, `cancel_experiment`, `cancel_job`, `cancel_task`, `cascade_delete_bus`, `cleanup_orphan_vintages`, `clear_audit_log`, `clear_chat_history`, `clear_uploads`, `cluster_network`, `compare_supply_architectures`, `compare_system_types`, `create_carrier`, `create_chart`, `create_component`, `create_project_from_template`, `create_project_snapshot`, `create_scenario`, `define_participants`, `delete_decision_study`, `delete_project`, `delete_project_snapshot`, `delete_upload`, `delete_vintage_bounds`, `derive_lengths_from_geometry`, `discuss_project_run`, `end_campaign`, `fetch_site_context`, `force_reset_simulation`, `import_input_workbook`, `import_map_geometry`, `import_meter_data`, `import_project_bundle`, `import_urdb_tariff`, `load_project`, `prepare_experiment`, `preview_project_changes`, `propose_memory`, `put_library_item`, `put_stress_scenarios`, `recalculate_line_lengths`, `reconcile_experiment`, `reconstruct_network_from_image`, `record_asset_health`, `refresh_experiment`, `rename_project`, `rescale_line_impedances`, `reset_network`, `resolve_task_step`, `restore_project_snapshot`, `resume_task`, `run_business_case`, `run_coupling_loop`, `run_decision_study`, `run_eh_study`, `run_fmea_sweep`, `run_frontier_study`, `run_investment_case`, `run_margin_loop`, `run_mc_study`, `run_sensitivity_sweep`, `sample_representative_weeks`, `save_fmea_worksheet`, `save_project`, `save_project_a_copy`, `save_project_as`, `set_business_case_lines`, `set_energization_period`, `set_finance_inputs`, `set_investment_period_weightings`, `set_investment_periods`, `set_multi_period_snapshots`, `set_project_sites`, `set_requirement`, `set_site_anchor`, `set_site_connection`, `set_snapshot_weightings`, `set_snapshots`, `set_study_parameter`, `set_vintage_bounds`, `set_weather_choice`, `site_scene_apply`, `site_scene_cancel`, `solve_queue_abort`, `solve_queue_cancel_queued`, `solve_queue_clear_finished`, `solve_queue_dismiss`, `solve_queue_enqueue`, `solve_queue_requeue`, `start_campaign`, `start_decision_study`, `start_experiment`, `start_task`, `update_component`, `update_decision_study`, `update_meta`, `update_project_flow_scope`, `update_project_layout`, `update_project_scenario_metadata`, `update_project_settings`, `update_solver_config`, `upload_snapshot_weightings_csv`.

## Comments

GO conditions for 43a (solve queue, GK B (96) NOT OK @299cf37a):

- Abort reads `cancelled` only for a job kind whose stop is confirmed (`outcomes._queue_stop_confirmed`); a started blender_scene, campus, ic_sensitivity or scenario_bundle job reads `cancel_requested`.
- A call with nothing to do (`nothing_to_cancel`, `nothing_to_clear`, `already_dismissed`) never reads completed. The repo has no dedicated no-op outcome, so it reads `failed` with that reason, as undo's `nothing_to_undo` does.
- Only the request's own rows and jobs are judged: a bad unrelated row changes no verdict, a bad request row reads uncertain.
- `cancel_job` and `force_reset_simulation` stay unverified for now (no single store reads them back).

## Final disposition (slices a to g)

Moved to `read_back` (PRs): solve queue (#2703), project lifecycle (#2717), network edits (#2723), decision-study records (#2728), library, tariffs and uploads (#2730), tasks, experiments and campaigns, except the three tools in the table below (#2735), grid compliance (slice g, the six `grid_compliance_*` tools). Run `python -m harness.effect_map` for the current table; the tools below stay `unverified`, each with its reason, and each needs its own ticket if the owner wants it.

| Tools | Reason left unverified |
|---|---|
| `activate_project`, `load_project` | switch or load the live session's network: a session binding, not a stored row |
| `save_project`, `save_project_as`, `save_project_a_copy`, `restore_project_snapshot` | write a whole bundle whose expected bytes have no second renderer |
| `create_project_from_template`, `import_project_bundle` | build a new project from a template or an upload; a second renderer of the template is a ticket of its own |
| `update_project_flow_scope`, `update_meta` | normalised by a service the read-back would have to re-run |
| `set_project_sites`, `set_site_anchor`, `set_site_connection`, `set_energization_period` | project files and live network rows, a separate store |
| `cluster_network` | result depends on the clustering algorithm; no second renderer |
| `reset_network` | unbinding the chat session is session-only; an emptied network has no request to bind to |
| `upload_snapshot_weightings_csv`, `sample_representative_weeks` | the first needs its own CSV parser as the expectation; the second draws random weeks |
| `derive_lengths_from_geometry`, `recalculate_line_lengths`, `rescale_line_impedances` | expected values come from the geometry service the tool itself calls |
| `set_vintage_bounds`, `delete_vintage_bounds`, `cleanup_orphan_vintages`, `apply_equipment_mapping`, `create_chart`, `create_scenario` | each has its own store and reader |
| `cancel_job` | routes to any job family; no single store reads it (its own `job_adapters` re-read the job) |
| `force_reset_simulation` | resets the open project's foreground simulation; no store holds the effect |
| `start_decision_study` | creates a base project, a pack baseline network and an assumptions ledger |
| `abort_decision_study`, `abort_adequacy_study`, `abort_business_case`, `abort_investment_case`, `abort_multi_objective_front` | stop a run held in process memory |
| `run_decision_study`, `run_eh_study`, `run_fmea_sweep`, `run_margin_loop`, `run_mc_study`, `run_multi_objective_front`, `compare_supply_architectures`, `compare_system_types` | start background compute whose state is process memory while it runs |
| `run_business_case`, `run_investment_case`, `run_sensitivity_sweep` | start a run that stores its result through a router or service; own store and reader |
| `run_coupling_loop`, `run_frontier_study` | open work elsewhere |
| `set_study_criterion`, `reset_study_criterion`, `set_study_boundary` | write the study-chain basis, a different store |
| `set_finance_inputs`, `set_weather_choice`, `set_requirement`, `put_stress_scenarios`, `record_asset_health`, `save_fmea_worksheet`, `define_participants`, `set_business_case_lines`, `apply_business_case_preset` | each writes its own project-file, sidecar or session store through a normaliser the read-back would have to re-run |
| `apply_library_reference`, `apply_document_values`, `apply_commercial_document_values`, `apply_demand_from_excel`, `apply_project_changes`, `apply_front_point`, `reconstruct_network_from_image`, `update_solver_config` | write the live in-memory network or state (network-edit territory), not a stored file |
| `import_input_workbook`, `import_map_geometry`, `import_meter_data`, `export_eh_report_docx`, `export_chat_summary`, `preview_project_changes` | file or Library output from a parser or renderer with no second implementation to compare with |
| `campus_apply_control_strategy`, `campus_rejudge_emt_pack`, `site_scene_apply`, `site_scene_cancel`, `fetch_site_context` | recompute, judge or fetch upstream; effect not a request-keyed row |
| `resume_task` | its effect depends on a chat's in-flight turn and, for a run, on a continuation the runner takes; no end state in the checkpoint follows from the request |
| `refresh_experiment` | saves what the live job and run evidence read now; the stored ledger is a re-derivation of those, so a read-back would re-run the tool's own observation |
| `reconcile_experiment` | its outcome is chosen by the submission proof chain (`experiment_reconciliation._recover`), the tool's own computation |
| `clear_audit_log`, `clear_chat_history` | their own no-op and rotation rules |
| `propose_memory`, `discuss_project_run` | stage a proposal or bind a conversation; no stored effect to compare |

Reasons for the tools outside the project, network and decision-study families come from a read of each tool's dispatcher, not from a built adapter; a ticket would start by confirming them.

Follow-up: `.scratch/assistant-assurance/issues/changed-before-error-phrase-wrong-for-non-network-stores.md`.
