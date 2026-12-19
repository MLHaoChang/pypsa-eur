<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# An unsupported scene action gets a bare refusal, with no pointer to Site 3D

Status: ready-for-agent → fixed on master (b79b9634, 910bf745)
Type: task
Found by: SC-07 V-row gaps package (V98; GK B (107) plan condition G7)

## What happens

`site_scene_prepare` with an action chat does not serve (for example `generate_blender`,
`reconstruct_photos` or `export`) raises `invalid_input`: "Prepare: action must be one of
generate_native, edit_buildings, …" (`services/site_scene/chat.py`, `prepare`, the `CHAT_ACTIONS`
check). The words are true, but they do not say where the user does it instead. V98 asks that an
unsupported tool, field or checked path offer a truthful native-editor fallback.

A free-text goal already finds its place: `find_capabilities("Make a .blend of the campus")`
returns the `site_scene_blender_worker` not-via-chat entry (page Site 3D), and the export goal
returns `site_scene_export`. Only the typed refusal lacks the pointer.

## Question for triage

Should the refusal carry the matching `services/not_via_chat.py` entry (page and panel), or a
`ui-pointer` result instead of an error? Either touches `services/site_scene/chat.py` (GK B).

## Test that holds under every allowed fix

`tests/test_sc07_v_scene_gaps.py::test_v98_an_action_chat_does_not_serve_makes_no_preview_and_writes_nothing`
asserts only what holds for a refusal or a pointer: no preview, no card, nothing written.

## Resolution

Triage answer: the refusal carries the matching `not_via_chat` entry (`not_via_chat`, `page`, `panel` in the
error detail, reason appended to the message); it stays an `invalid_input` error, not a `ui-pointer` result,
so nothing in the apply chain can mistake it for a preview. Unmapped and non-string actions keep the bare refusal.
Tests: `tests/test_sc07_v_scene_gaps.py` (`test_v98_an_unserved_action_refusal_points_at_site_3d`, the unmapped and
non-string cases, and the held no-preview test).
