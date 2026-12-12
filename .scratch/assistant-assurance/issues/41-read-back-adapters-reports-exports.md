<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Read-back adapters: report and export tools

Status: done (41a-d; export_chat_summary stays unverified, see the 41d note)
Model: claude-sonnet-5-5
Review: GK B
Blocked by: none
Size: L
Type: task
Source: issue 11 S2 (GK B (77) S2.4: read-back adapters for more tool families are follow-up tickets)

## What is left

These 23 effectful tools map to `unverified` in `harness/effect_map.py`: nothing independent reads back their effect, so their `_outcome` reads "unverified" ("done, not checked"), and the late return of a task step that used one is no reconciliation evidence. For each tool, or a group that shares a store, add an adapter that reads the saved state after the call and compares it with what was requested. Then move the tool's row to the stronger postcondition (in its fragment's `EFFECTS`, or in `effect_map.ADAPTERS` for a monolith tool). Each moved tool also needs a test where a successful return with a wrong read-back is not completed (A3.6).

`python -m harness.effect_map` prints the current table.

Tools: `abort_report_generation`, `build_delivery`, `create_evidence_report`, `delete_report`, `export_asset_results`, `export_chat_summary`, `export_eh_report_docx`, `export_experiment_comparison`, `export_preview_png`, `export_report_docx`, `export_report_pdf`, `export_results_workbook`, `export_run_evidence`, `export_sensitivity_comparison`, `export_to_csv`, `export_to_excel`, `generate_report`, `generate_study_report`, `import_edited_report`, `propose_report_mapping`, `regenerate_report_section`, `set_report_mapping`, `set_report_template`.

## Progress

- 41b (branch `claude/aa41b-derived-export-readback`): `harness/derived_export_readback.py` reads back `export_run_evidence`, `export_experiment_comparison`, `export_sensitivity_comparison`, `export_asset_results` (content key) and `export_results_workbook` (weak: presence, About sheet, run id; never completed without a `run_id` argument). `export_eh_report_docx` stays `unverified` (timestamped name, random report id, live EH state).
- 41c (branch `claude/aa41c-reports-store-readback`): `harness/reports_store_readback.py` reads back `create_evidence_report`, `delete_report`, `set_report_template`, `set_report_mapping`, `import_edited_report` from `reports/<id>/` (meta.json, v<N>.json under `store.report_lock`; expected values from the arguments and the routes' own pure helpers) and `export_report_docx` / `export_report_pdf` from the sealed upload (sidecar names the requested report id, version and format; freshness and parsing reuse 41a). Left out: the evidence hash of a new report is not re-derived, a PDF is read only by its magic and seal (LibreOffice was not available to run a real conversion), the mapping job `propose_report_mapping` was left for 41d (read back there). Status not set to done: the mutant run and GK B review are pending.
- 41d (branch `claude/aa41d-report-jobs-readback`): `harness/report_jobs_readback.py` reads back `generate_report`, `regenerate_report_section`, `propose_report_mapping` (a new record in the process-local job registry, bound to the requested report id, section and mode; project bound by the on-disk job marker while running; once `done`, the stored version, title, template, language, generation receipt, untouched other sections and plan), `abort_report_generation` (job-cancel verdict: cancelled / cancel_requested; uncertain when the registry no longer holds the job or the job is another project's) and `generate_study_report` (the study's `report` aux file is new and names the study, `report_ref` points at it, the export upload is new and reads as its format). The four registry verdicts carry `check: process_local`. Stays unverified: `export_chat_summary` (its text is rendered inline from the live chat; there is no second renderer). Not read: instruction, summaries, variant and the default section set of a generate, the mapping job's language, the study export's content; a running job's title, template and language land only with the saved version.

