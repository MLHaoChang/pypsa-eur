<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Study runner follow-ups from te 12(b)

Status: done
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

A4. Leave the front's basis alone in this PR, as you propose, but file an issue: `front_edited_since` has the same self-staling with a campus draft. (Filed as issue 84.)

A5. Record this amendment under issue 59's `## Comments` next to G1–G6. Send me the sha.

### GK A (52), item 2 plan: GO with conditions K1–K11 (2026-12-12)

Q1: yes, drop the non-final closing re-solve. The live network is never touched, so its solved state and revision stay valid. Tests: (a) the live frames are byte-equal afterwards, and every reader that branches on `base_restored` or the restore word has a test for "not_needed (private copy)".
Q2: no, sizing stays out of scope. File an issue to move compare.py `_sidecars_changed` onto `study_basis`. (Filed as issue 85.)

K1 (GK A (32), #1772 D1). With the shared lock released, the live network can now be edited mid-run. The `restore="final"` path therefore re-reads the live revision under the shared lock it re-solves under, and compares it with the revision P1 captured. If it moved, including through a solver-config write, which bumps the revision, it neither writes cfg nor re-solves. The record then says the final apply was withheld because the network was edited during the run, and it never shows the final result as applied. Test: an edit made while `_solve_once` blocks leads to no cfg write, no live re-solve, and the withheld wording.
K2. Results are unchanged. For each of the four LP runners, the loop's result on an existing fixture (m*, the frontier points, the FMEA rows, the coupling iterates) equals master's, either as a literal recorded on master or against the existing tests' literals, never against the same code run twice. Only where the loop runs and which lock it takes may change.
K3 (GK A (41), #2186). The worker writes to the record captured at start, under that record's own lock, only while it is still the slot's current record. It writes any project output only to the project captured at start, never to the active one. Test a project switch during a blocked solve.
K4. The P5 widening reads only bases that `study_basis` built. Mark them (e.g. `"basis": "study_basis"` on the record) and read only marked records. The front record's byte-digest `sidecar_digests` must never go through `study_basis_changed`, which would leave it stale forever; issue 84 owns the front. Campaign entries stay revision-only. Test both.
K5. A record without a basis keeps revision-only only if it was written before this PR (no marker). A run of these runners after this PR always records a basis. A saved project whose basis can't be read or is missing reads unknown (A1, GK A (49) #5).
K6. P1 is a pure refactor for the EH study: G1–G6 and the A1–A5 tests pass unchanged, with byte-equal results. Consider shipping P1 as its own PR first (about 150 lines, easy to verify), then P2–P5. (Done: #2663.)
K7. Tests (a) use event-based blocking and `lock.acquire(timeout=5)` asserts, not sleeps. G4 cleanup per runner covers success, abort, and an exception before the first solve.
K8. Run each runner's existing test file at the head, list each changed assertion in the body with why, and report the mutant survivors.

P6 (empty `LIVE_NETWORK_STUDIES`): GO in this PR, with:
K9. Emptying the set is what makes K1 live: an edit during margin/coupling is now possible. So the K1 test (edit while `_solve_once` blocks → no cfg write, no live re-solve, withheld wording) is required, not optional. Add the same for an edit that lands between the loop's end and the final hold.
K10. Every flipped assertion in test_live_network_untouched.py and test_assistant_capabilities.py becomes "allowed, and the finished record reads stale (revision or study_basis)", asserted on the record, not only on a 200. STUDY_KEYS gating of save, switch, load and delete stays, with its tests unchanged.
K11. main.py:1086 and harness/loop.py:3026 are the edit gate and the chat harness, GK B's surface (GK-SPLIT-1). Ask GK B (95) to co-review those hunks, and name that in the PR body. If emptying the set changes what the assistant says while a study runs, that wording goes to UX as well.

### UX (47), item 3 plan: GO (2026-12-12)

U1: GO, with one change. The pill reads "Aborting study…" and the Abort button already reads "Aborting…", so a third "Aborting…" on Run is a duplicate. Keep Run's own label, disabled (the pill beside it states the true state, (ao)). Never "has not run".
Delete: auto-abort any study through the one stopRunningStudy path. The user has already confirmed, and the delete confirm says "…and any study running on it stops" (UX 46's #2604 decision). Check that the confirm text shows for every study, not only EH.
Switch: EH stays as today (te 25). Any other study gets the #2604 refusal form, cause first: "<Label> is running on <project>. Wait for it to finish, or abort it, then switch." Put one Btn on the same line, "Abort and switch", which runs stopRunningStudy and then switches. A tab click never throws away a long Expert study unasked.
Both use the loading toast "Stopping <label> before switching…/deleting…" and the timeout line "<Label> is still stopping. Try again in a moment." The tab and project stay unchanged on timeout or a probe failure. Raw axios text never shows; use the study label, never the key.

### GK B (95), item 3 route (GET /results/running_study): GO with T1–T8 (2026-12-12)

T1. The key→abort-path map is exhaustive and pinned to the backend: a backend-emitted table of STUDY_KEYS (key, label, abort path) is read by both suites, and the frontend map equals it exactly (GK B (94) ruling 1, SCAN-EXACT-1). A STUDY_KEYS entry added later with no abort path fails a test. Every abort path in the table resolves to a real route in `app.routes`.
T2. One study or many: `running_study_key` returns the first live one. Either show, with a test, that the 409 mesh (`study_state.study_running`) admits only one study per project at a time, or return all running keys and have the frontend stop each. Pick one, and state which in the body.
T3. Scope beyond STUDY_KEYS: say what happens to the other jobs a switch or delete could strand (investment and business-case jobs and `rpt:` report jobs, per test_lv11a_job_contract). They are stopped too, or they survive a switch safely, with the reason and a test (RUN-NEVER-ORPHANED-1).
T4. Switch and delete wait for the stop. A delete or switch does not go ahead while the study is still `aborting`. The frontend polls the route until `study` is null, bounded, with a stated timeout, and a timeout refuses the switch or delete with a reason. Otherwise the backend delete or switch refuses with a typed 409 while a study runs. Name which, and test the timeout path or the 409.
T5. `aborting` reads `stop_event.is_set()` on the live record. A record with no `stop_event`, or an unreadable record, never raises: it reads not running, or a typed refusal, never a 500. Test it. The route reads the active project's state through the same accessor the study routes use. Your "another project's study is never reported" test switches the active project with a study running in the first.
T6. Route rows: route chat disposition (not-via-chat, with your reason), route-parity declaration, golden route surface, write_surface_lock_policy (read, no lock) and project-route ACL policy (say whether a viewer may read it; the abort it leads to is a write). Run test_route_chat_disposition, test_project_route_acl_policy, test_write_surface_lock_policy, test_golden_coverage, test_viewer_role_gate and `assistant_route_parity.py --check` at the trial merge.
T7. Frontend: `stopRunningStudy` tests cover idle (no abort called), each key (the right path called), an abort that fails or times out (the switch or delete does not proceed silently), and `aborting=true` on entry (it waits, with no second abort).
T8. Mutants: one per part of the route (key read, label, aborting, project scoping, error path), the map lookup, the wait loop's exit and timeout, and each call site (switch, delete). List the survivors in the body.

Done (2026-12-12): item 1 (P1) in #2663, item 2 (P2–P6) in #2671, item 3 (stop a running study) in #2674. Follow-ups: 85 (sizing on study_basis), 86 (verdict names an engine key), 87 ("Check risks" second start), 88 (restore chip and withheld verdict name only what happened).
