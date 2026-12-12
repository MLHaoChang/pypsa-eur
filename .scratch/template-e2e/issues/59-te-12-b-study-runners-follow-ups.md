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
