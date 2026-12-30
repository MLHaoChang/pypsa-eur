<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Two intermittent CI failures seen on 2026-12-09

Status: done (#3103, #3173); merged 2026-12-24, checked against master 2026-12-30
Type: task
Review: GK B
Size: S
Source: coordinator follow-up list (#2415, #2423), filed 2026-12-09

## What happened

Both failed once in CI and passed on a re-run; neither is tied to the PR it hit.

1. `tests/test_site_scene_associations.py::test_a_threaded_placement_apply_and_a_crud_edit_keep_both_sites_writes[rename]` failed with `revision_conflict` on #2415.
2. `tests/test_profile_gen_pending_io.py` failed on one GUI backend shard of #2423 with a FileNotFound race; it passed 3/3 locally and after one `rerun-failed-jobs`.

## Done when

Each test's race is found and fixed, or the test is made deterministic. Never skip or quarantine either test.
