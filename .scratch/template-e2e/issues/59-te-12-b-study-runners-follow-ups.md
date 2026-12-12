<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Study runner follow-ups from te 12(b)

Status: ready-for-agent
Model: claude-opus-5-5
Review: GK A
Blocked by: none
Size: L
Type: task
Source: te 12(b) hand-off (#2091, #2102); te 12 session is live, so this is a new file (filed 2026-11-28 from the coordinator's follow-up lists)

## What is left

- A private solving context for the EH study and its front stage (own PR). A bare `ProjectContext(network=copy)` broke the `solve_target_context` readers.
- The other study runners (sizing, margin, frontier, coupling loops, mc, fmea sweep) are still under the shared mutation lock.
- UX: Guided Abort has no "Aborting…" state; a project switch or delete during a study gets 409 (`abortRunningSim` keys on `lock_held`).

## Comments

### GK A (52), item 1 plan: GO with conditions G1–G6 (2026-12-12)

G1 (GK A (49) #3, #2554). Keep the digests `_snapshot_sidecars` returns on the study's record/result (`sidecar_digests`, as the front does at front_runner.py:189-193). Whatever tells the readers the EH study is fresh (the `study_edited` input to grid_readiness, the review and the Guided headline) reads stale when a sidecar the study read has changed since start, and unknown when there is no basis or it can't be read. Reuse `sidecars_changed` / the `front_edited_since` pattern, and never let missing read as fresh (GK A (49) #5). A saved project with no basis is unknown; an unsaved project with no dir is False, as `sidecars_changed` already does. Test: edit the island sidecar on the live project after a finished study, and the lole row (or whatever that freshness drives) reads stale, not current.

G2. Build the ctx's `solver_state["solver_config"]` from the same cfg object every stage uses, after the pack patch, not the pre-patch copy taken inside the hold. Test (a) checks identity with `is`, and checks a patched field (the pack target).

G3. Nothing the run writes reaches the project. Test: after a finished study, every sidecar in the live project dir is byte-identical (filecmp) to before. In the PR body, list any `storage_dir` writer reachable from a stage.

G4. Open the try/finally that rmtree's the snapshot right after the hold, so a failure in the pack patch or preflight also cleans up. The worker's finally does the removal, never the abort route. Test (e) includes an exception raised before the first stage.

G5. In the PR body, list every ProjectContext field you leave at its default, with one line each on why no stage reads it (project id, name, dirs, autosave hooks). Keep the eh_site pilot test green as you said, and also run test_front_runner and the eh_study/eh_study_runner test files at the head.

G6. A `storage_dir` given to `run_front_study` is the snapshot. Check that the front's own `sidecar_digests` then equal the study's, and pin that equality in test (b).

### GK A (52), #2653 campus basis amendment: GO on (A) with A1–A5 (2026-12-12)

CI found that G1 made the study read stale after a campus draft (`test_dc_one_run_feeds_checks.py`): `draft()` writes `campus_input.yaml` from the study's run and then reads `edited_since`. A solve reads that file only for `campus.f_hz`.

A1. The campus entry in the basis is the effective `campus_f_hz(dir)` value. When `campus_f_hz` raises (not YAML, a frequency other than 50/60, or IslandRefusal because gridspine is missing), that entry is a distinct "unreadable" marker. `_eh_sidecars_changed` then returns None (unknown), never False. "No file" and "file stating 50" are the same effective input, so they compare equal.

A2. Add a guard test so the basis can't drift silently: under services/solver/ and services/results/ (and any module a study stage imports that reads a sidecar), no code other than `campus_f_hz` opens the campus file (CAMPUS_FILE / "campus_input.yaml"). A new reader must fail that test and force the basis to widen.

A3. Tests: (i) a study, then a campus draft that keeps f_hz, reads fresh, and test_dc_one_run_feeds_checks goes green with its assertions unchanged; (ii) f_hz 50→60 reads stale; (iii) an invalid campus file reads unknown. The other sidecars stay byte digests, so re-run test_eh_record_reads_stale_after_a_sidecar_edit unchanged.

A4. Leave the front's basis alone in this PR, as you propose, but file an issue: `front_edited_since` has the same self-staling with a campus draft. (Filed as issue 81.)

A5. Record this amendment under issue 59's `## Comments` next to G1–G6. Send me the sha.
