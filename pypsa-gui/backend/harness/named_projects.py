"""Which argument of a tool names a project, for the one check of
`harness.restrictions`.

A tool that is not a read and is in none of the tables works on the open
project; `tests/test_named_projects.py` lists those, and fails on a tool or a
project argument that is in no list.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

_PROJECT_ID = (
    "apply_default_series",
    "apply_generated_profile",
    "apply_generated_profiles",
    "campus_apply_control_strategy",
    "campus_apply_gfm_settings",
    "campus_apply_island_cuts",
    "campus_cancel_island_cuts",
    "campus_cancel_milp",
    "campus_clear_island_cuts",
    "campus_confirm_grid_code_limit",
    "campus_delete_grid_code_document",
    "campus_delete_grid_code_draft",
    "campus_delete_published_grid_code",
    "campus_draft_campus",
    "campus_extract_grid_code",
    "campus_new_grid_code_draft",
    "campus_publish_grid_code",
    "campus_recommend_gfm_settings",
    "campus_rejudge_emt_pack",
    "campus_remove_island_cut",
    "campus_reset_grid_limit",
    "campus_reset_library",
    "campus_run_island_study",
    "campus_run_study",
    "campus_save_campus",
    "campus_save_grid_code_draft",
    "campus_set_grid_limit",
    "campus_set_island_config",
    "campus_set_library",
    "campus_set_switchgear_bays",
    "campus_start_milp",
    "campus_upload_grid_code_document",
    "confirm_unrecorded_series",
    "generate_availability_profile",
    "generate_load_profile",
    "generate_renewable_profile",
    "generate_series_profile",
    "gridspine_assess_connection",
    "gridspine_compute_capacity",
    "gridspine_edit_template_param",
    "gridspine_export_handoff_bundle",
    "gridspine_run_pipeline",
    "gridspine_set_dispatch_source",
    "gridspine_update_config",
    "gridspine_upload_external_dispatch",
    "gridspine_upload_readback",
    "pending_profile_from_current",
    "preview_default_series",
    "refine_generated_profile",
    "set_weather_choice",
    "solve_queue_enqueue",
    "upload_load_profiles_file",
    "upload_series_file",
)
_NAME = (
    "create_project_snapshot",
    "delete_project",
    "delete_project_snapshot",
    "fetch_site_context",
    "import_map_geometry",
    "put_stress_scenarios",
    "record_asset_health",
    "rename_project",
    "restore_project_snapshot",
    "save_fmea_worksheet",
    "save_project",
    "save_project_a_copy",
    "save_project_as",
    "set_energization_period",
    "set_project_sites",
    "set_site_anchor",
    "update_project_flow_scope",
    "update_project_layout",
    "update_project_scenario_metadata",
    "update_project_settings",
)
_PROJECT = (
    "abort_decision_study",
    "compare_supply_architectures",
    "compare_system_types",
    "delete_decision_study",
    "generate_study_report",
    "run_decision_study",
    "set_study_parameter",
    "start_decision_study",
    "update_decision_study",
)

#: The project the tool works on. The caller's role and saved rule for it count.
CHANGES: dict[str, tuple[str, ...]] = {
    **dict.fromkeys(_PROJECT_ID, ("project_id",)),
    **dict.fromkeys(_NAME, ("name",)),
    **dict.fromkeys(_PROJECT, ("project",)),
    "create_scenario": ("base",),
    "run_sensitivity_sweep": ("baseline_project_id",),
}

#: A project the tool opens or takes data from and leaves as it is. The tool's
#: own access check decides.
READS: dict[str, tuple[str, ...]] = {
    "activate_project": ("project_id",),
    "export_sensitivity_comparison": ("baseline_project_id", "case_project_ids"),
    "gridspine_set_dispatch_source": ("from_project",),
    "load_project": ("name",),
}

#: The name of a project that the tool creates.
CREATES: dict[str, tuple[str, ...]] = {
    "create_project_from_template": ("new_name",),
    "create_scenario": ("new_name",),
    "gridspine_create_study": ("name",),
    "import_input_workbook": ("name",),
    "rename_project": ("new_name",),
    "start_decision_study": ("base_project_name",),
    "start_task": ("run.intake.project_name",),
}


#: A job of the solve queue the tool stops or repeats: its project
#: counts like a named one. A run by another handle is the open project's
#: (`harness.job_adapters` refuses `job_project_mismatch`).
JOBS: dict[str, str] = {
    "cancel_job": "job_id",
    "solve_queue_abort": "job_id",
    "solve_queue_requeue": "job_id",
}

#: Every waiting job the caller may cancel, so each one's project.
ALL_WAITING_JOBS = frozenset({"solve_queue_cancel_queued"})


def changed(
    tool: str | None, args: Mapping[str, Any] | None
) -> tuple[tuple[str, str], ...]:
    """What this call reaches beside the open project: ("project", id or name),
    ("job", id) or ("waiting_jobs", "")."""
    args = args or {}
    if tool in ALL_WAITING_JOBS:
        return (("waiting_jobs", ""),)
    kind, keys = (
        ("job", (JOBS[tool],))
        if tool in JOBS
        else ("project", CHANGES.get(tool or "", ()))
    )
    found = ((kind, str(args[key])) for key in keys if args.get(key) is not None)
    return tuple(dict.fromkeys(found))
