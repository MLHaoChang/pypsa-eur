<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# LG-17a: a library-reference edit card binds no project identity

Status: needs-triage
Type: bug
Found by: LG-17 PR1 (GK B (111) probe, confirmed by `test_a_card_shown_for_one_project_refuses_in_another_with_identical_rows`)

`harness/edit_card._digest` binds only what the card shows. A card previewed in project A applies with 200 in project B when B's target asset shows identical old values (HTTP `POST /api/network/library_reference/apply`, and a chat card approved after the open project changed). LG-17-03 expects a cross-scope apply to refuse.

Pending: `test_a_card_shown_for_one_project_survives_a_switch_without_touching_the_first` (http and chat) records the outcome under the `lg17a_outcome` property without asserting it, and asserts only that the switch happened and the first project is untouched. The fix adds the refusal assertions: `edit_preview_stale` (or its successor kind) and nothing moved in the open project. The fix is an edit-card change (affects every edit tool), so it needs its own GK-reviewed PR; not part of LG-17 PR1.
