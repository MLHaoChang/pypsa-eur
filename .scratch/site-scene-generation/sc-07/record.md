<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# SC-07 implementation record (S7)

Head audited: master `e6517eb29b6a09f44d66feff083c735cb4788853` (2026-12-01).

## S1–S6 on master

Every slice's merge commit is an ancestor of the audited head (GitHub compare, status `ahead`):

| Slice | PR | Merge commit | Tests on master |
|---|---|---|---|
| S1 tools | #1222 | 4382bc36 | `tests/test_sc07_scene_tools.py` |
| S2 companion entry points | #1226 | 5a6a7da2 | `frontend/src/site3d/SiteCompanion.test.tsx` |
| S3 task step and recovery | #1238 | 33af5527 | `tests/test_sc07_task_step.py`, `test_harness_run_skeleton.py` sweep |
| S4 bindings through chat | #1263 | b008c75d | `tests/test_sc07_bindings.py` (H4 at the "a scene apply changes no model value" block) |
| S5a receipts | #1275 | 34b9337a | `tests/test_sc07_receipts.py`, `AssistantResultCard.test.tsx` |
| S5b partial card, Resume, ACK | #1295 | 714077b5 | `tests/test_sc07_s5b_*.py`, `test_sc07_site3d_ack.py`, `siteResume.test.tsx`, `partialMapping.test.tsx`, `ChatPanel.site3dOpen.test.tsx` |
| S6a results read | #1674 | d42349a0 | `tests/test_sc07_results_read.py` |
| S6b integrated journey | #1701 | d0c26296 | `tests/test_sc07_integrated_journey.py` |
| S6c Explain these results | #1702 | 3be79e9e | `SiteCompanion.test.tsx` |

`python3 -m pytest -q -p no:warnings tests/test_sc07_*.py` (backend, the session's venv): all pass at the audited head.

Condition spot checks: G1–G6 and G11 in `services/site_scene/chat.py` with the S1 tests; G7 now reads as S3's
state (`site_scene_apply` in `BOUND_CONTEXT_TOOLS`, `services/run_profiles.py`); N1–N8, H1–H8, J1–J6, V1–V5,
1a (`assistant_tasks.py` `next_step.error_kind`) and 2a (`previews_not_cancelled`) each have their test.
Wording drift from the issue's summary words, not a defect: S2 shipped "Explain <part or building>" and
"Ask for help" (shown only on a `/flow` blocker, U3), not the literal "Explain this" and "Help with the
current blocker".

## Journey evidence (S7)

`pypsa-gui/frontend/scripts/sc07-s7-journey-shots.mjs` (wire: `composer-fixture.py --journey sc07s7`),
images in `evidence/s7/` (the `.small.png` copies from `scripts/coord/shots.sh`), each in Expert and Guided, full page and close crop:

1. `journey-1-site`: a Site from coordinates, adopted, four buildings generated (real routes); Site 3D.
2. `journey-2-card`: the chat maps a building to the IT load, the scene card (real).
3. `journey-3-receipt`: Approve, the receipt; the binding is read back from the scene route (real).
4. `journey-4-denied`: a second mapping, Deny; nothing bound (read back, real).
5. `journey-5-no-provider`: MOCKED provider flag (`chat_ready` false on the real health/profile answers).
6. `journey-6-manual-preview`, `journey-6-manual-applied`: with no provider, the denied mapping done by hand in the Model part (real routes).
7. `journey-7-results`: the ordinary run route solves; "Explain these results" answered by a real `site_scene_results` call.

Command: `npm run build && PYPSA_COMPOSER_PYTHON=/root/.venv-pypsa-gui/bin/python node scripts/sc07-s7-journey-shots.mjs`.
Last run: passed, 32 images, 780 s (`evidence/s7/report.json`). The frontend was built from master
e6517eb2 plus this branch's scripts (no app code changes on the branch).
Each mode maps unmapped buildings only, and its chat card keeps the earlier mappings ("Keeps … no change").
The manual attach lands on whichever unmapped building the canvas click selects (report: Expert the
depot, Guided the lab); the script checks that exactly one new mapping, the denied item, landed.
The solve needs an electrolyser on the hydrogen bus, which the `sc07s7` wire adds to the S5 test network.
Not shot: the template/horizon/carrier sections of the journey (their own packages' evidence), Readiness as a page.
Seen in the shots, not changed here: the Results part line "Not available yet: comes in a later version ›
Results"; the Resume line still offers the denied previews ("(1 more)"), issue 11.

## V rows

| V | Proof on master | State |
|---|---|---|
| V61 | `test_sc07_integrated_journey.py` (bind through card; results then out of date) and the S7 shots | partial: template, horizon and carrier steps are not in this journey |
| V62 | `test_sc07_scene_tools.py::test_a_forged_hint_for_another_projects_site_shows_nothing_of_it`; `test_site_scene_proto_assistant.py::test_site_scene_ui_context_never_carries_a_mesh_and_does_not_change_the_offer` | partial: section or run change refresh not tested by name |
| V63 | `test_sc07_integrated_journey.py` (comment only) | partial: no assertion that a chat claim cannot complete a section |
| V64 | `test_sc07_scene_tools.py::test_a_scene_moved_after_the_card_is_stale_and_writes_nothing`; denied card in `test_sc07_integrated_journey.py`; shot 4 | partial: expiry and revoked access |
| V65 | `test_site_scene_placement.py::test_a_failed_placement_after_a_create_is_retried_without_a_second_create`; `test_site_scene_proto_generation.py::test_a_crash_after_the_pointer_commit_is_read_back_not_reapplied` | proven |
| V66 | `test_sc07_integrated_journey.py::test_a_reload_resumes_the_open_preview_and_reexecutes_nothing`; `siteResume.test.tsx` | partial: project switch clearing guidance |
| V67 | `test_sc07_integrated_journey.py::test_a_denied_card_binds_nothing_and_the_routes_reach_the_same_site`; `test_site_scene_proto_flow_verdicts.py::test_optional_engines_never_enable_and_never_block_native`; shots 5–6 | partial: provider down mid-turn |
| V68 | `test_sc07_bindings.py::test_an_instruction_shaped_load_name_is_fenced_data`; `test_site_scene_proto_geometry.py::test_a_missing_or_unknown_unit_is_refused_not_guessed` | partial: missing cost or load clarification |
| V69 | `test_sc07_results_read.py::test_the_values_equal_an_independent_read_of_the_network`, `::test_out_of_date_results_carry_no_numbers_and_say_so`; shot 7 | partial: mass and energy against allocated values |
| V70 | `ChatPanel.site3dOpen.test.tsx`; `test_sc07_site3d_ack.py::test_no_network_issues_no_site3d_ack` | partial: Guided/Expert parity of the return and selection kept |
| V71 | `test_sc07_scene_tools.py::test_the_tools_are_registered_with_their_tiers_routes_and_cards`, `::test_every_scene_kind_a_chat_tool_can_raise_is_declared`; route parity (S7) | partial: adopt is still held (see below) |
| V72 | `test_sc07_task_step.py::test_a_dead_preview_is_never_retried`, `::test_an_unknown_outcome_with_no_receipt_is_never_approved_again` | partial: worker timeout and late completion |
| V91 | `test_site_scene_proto_assistant.py::test_scripted_guided_site_setup_journey_is_read_only` | partial: prototype only |
| V92 | `test_sc07_bindings.py::test_a_chat_placement_changes_the_scene_only`, `::test_a_chat_preview_is_the_routes_preview` | partial: no battery adjustment case |
| V93 | `test_sc07_bindings.py::test_several_loads_on_one_building_with_their_shares`, `::test_a_split_without_shares_is_refused_not_invented` | partial: no-duplicate-Load not asserted by name |
| V94 | `test_site_scene_placement.py::test_placing_existing_equipment_changes_the_scene_only`, `::test_placing_a_component_the_model_lacks_is_refused` | partial: conversational bounded set |
| V95 | none found | open: output-to-storage request inspecting native ports |
| V96 | `test_sc07_bindings.py::test_a_model_edit_and_its_mapping_are_two_cards`, `::test_the_scene_card_names_each_target_and_changes_no_model_value` | partial: native schema and unit resolution |
| V97 | `test_sc07_results_read.py::test_products_and_inputs_keep_their_roles_and_units`, `::test_a_snapshot_outside_the_run_is_unavailable_and_a_bad_one_is_invalid` | partial: output shown as a component |
| V98 | `test_sc07_task_step.py::test_a_retry_is_no_card`, `::test_a_fault_after_the_bindings_retries_to_one_set_of_bindings` | partial: native editor fallback for unsupported tools |

The mapping was made by search of test names and docstrings. "Partial" means no test by name proves
the rest of the row; it may still hold.

## Route parity

- `POST …/scene/proposals`: served by `site_scene_prepare` (read tier, no card). Declared in
  `non_mutating_routes`: it stores only an in-memory, owner-capped preview until the carded apply.
- `POST …/scene/adopt`: still `held-by-spec` under issue 08. GK B ruled adopt route-only in S1. Owner
  question sent to the coordinator (2026-12-01): an owner decision for a `ui-pointer`, a new issue to
  hold it, or a carded tool. Issue 08 cannot read done while this hold stays.

## Found while capturing

- Issue 11: a denied scene card leaves its preview open, so Resume offers it again
  (`issues/11-denied-scene-card-leaves-preview-open.md`).

## Not done here

The manifest's SC-07 units stay as they are: the V rows above are not all proven. A separate authorized
real-provider evaluation (conversational quality) has not run.
