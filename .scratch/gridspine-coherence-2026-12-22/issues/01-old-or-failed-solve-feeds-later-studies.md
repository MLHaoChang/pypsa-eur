<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 01 A kept or failed solve feeds the planning and campus studies, which then read current

Status: ready-for-agent
Size: M
Review: GK A + GK B
Source: GridSpine coherence review 2026-12-22, master f11b1555
Evidence: CONFIRMED, re-run by the review: `repro/E/test_e1.py`, `test_e5b.py`; `repro/A/a7_e2e.py`
Related: ../../walkthroughs/e2e-2026-12-22/dc-expert/issues/14, 15 (same family, other readers)

## What

After a value edit or a failed solve the project keeps its previous dispatch (intended; owner decision PG13-STALE-1 withholds *results* from such a run). The studies that read the saved `network.nc` check only that a dispatch exists:

- Planning study: with every unit cut to 100 MW and saved, the study completed, read `current`, and used a unit at 1100 MW. With demand raised 30 % after the solve, 8049 MW of load met 6192 MW of generation and the slack took 2164 MW, with no warning.
- Campus study: load 40 to 90 MW, no valid re-solve. The run was accepted, read `stale: False` and returned the 40 MW sizing. An infeasible re-solve gave the same. The investment case, control strategy, scorecard and the PSS/E and PowerFactory exports read this run.

## Fix and acceptance

Extend PG13-STALE-1 to the study starts: one "is this saved dispatch current?" check, refused with a typed "out of date, re-run" reason, at source selection, at start and at the worker's run. `provenance_graph.runs.kept_run_stale` answers it for the open project; the planning study's source is another, saved project, so the answer has to be readable from the saved file.

- [ ] An edited-and-saved project, and one whose last solve failed, are refused by both studies with a named reason (tests red on master)
- [ ] An edit the dispatch does not depend on is still accepted
- [ ] A file saved before this change, whose state cannot be known, says so and is never called current

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/` or `.scratch/`.

`services/gridspine_service.py:510`, `services/campus_electrical_service.py:1000, 1402, 2889`, `services/provenance_graph/runs.py`

## Comments

**2026-12-22 · Correction by the review.** The plan sent to the reviewers said a failed solve leaves the last good dispatch and fingerprint intact. The app gatekeeper showed that this is wrong for a rolling-horizon solve (C3 below).

**2026-12-22 · Plan GO with conditions, app half, session_01G7qCujS8GrGXiemk4e3GT3 (verbatim).** GK A's ruling on the engine half was still open when this was recorded.

> GO with conditions: app half of GridSpine coherence 01, read against master 5e7e3d97. GK A's ruling on the engine half still applies. Please record these conditions in the issue's `## Comments`.
>
> **Your questions**
> - a. Unknown: accept the start and record "solve not verified". Never call it current. See C2 for what does not count as unknown.
> - b. Cost: at start only, never on a polled read. Give measured times on a full-year hourly network in the PR body, for the request and for the worker.
> - c. Status: 409, not 422, because re-solving clears it and the project state is the conflict. Use one kind for both studies, written as a literal in the detail dict: `{"error_kind": "saved_solve_out_of_date", "message": ...}`, plus a `tool-error-kinds.d/` fragment. "Never saved" and "not solved" stay 422 as they are. The frontend's `formatApiDetail` already reads `message`.
>
> **Conditions**
> - **C1. One rule.** Both studies call the same function and the same refusal builder. Neither has its own compare or its own sentence. Use the fingerprints, not `kept_run_stale`: that needs the edit marker, so it misses a changed solver setting followed by a failed solve.
> - **C2. What counts as out of date without a matching fingerprint.** Refuse, and do not read unknown, when:
>   - `dispatch_status` is stale (an asset was added or removed);
>   - no fingerprint is recorded and either the `assistant_edit_kept_run` marker stands or the saved `metadata.json` condition says the last solve failed;
>   - a fingerprint is recorded but the current inputs cannot be hashed (fail closed, ADR-0001). The message says "could not be checked".
>
>   A save that lands during the read (`StepStale`) is refused with "try again", not "out of date". Each case needs its own test.
> - **C3. A failed solve can change the dispatch.** Your reading that a failed solve leaves the last good run intact is wrong for rolling horizon. I ran a 4-hour, 2-window case in PyPSA: the first solve gave 50, 50, 50, 50. After a load edit that made window 2 infeasible, the dispatch was 90, 90, 50, 50. `solver_service.py` drops the fingerprints only when recording them fails, so undoing the edit and saving would match the old fingerprint and read current on a mixed dispatch. A solve that ends failed or aborted after writing any dispatch must not leave a matching record. Check plain rolling, operational rolling and myopic, and an abort between windows. Add a red-first test through the real solver: solve, edit, failed rolling solve, undo, save, start. An infeasible full-horizon solve followed by an undo stays accepted. Tell GK A, since this touches the solver.
> - **C4. The gate sits where the work runs.** Put the campus check inside `run()`, not only in `enqueue_run` and `run_queued`: `campus_island_cuts._rerun` calls `run()` directly. For planning, cover both `run_pipeline(queued=False)` and `run_study_dir`. The queued GridSpine path records `f"{type(exc).__name__}: {exc}"`, so check that the job error is a readable sentence, not a printed dict.
> - **C5. The campus draft.** `_planned_draft` takes ratings and hourly tables from the same saved dispatch, so a draft on an out-of-date solve is refused the same way. The same goes for `refresh_ratings` and `cut_estimates` in `campus_island_cuts.py`. `island_study` solves for itself, and `_fixed_ratings` and `_class_index` read no dispatch, so leave those. List every `_network(project)` caller in the PR body as gated or not, with the reason.
> - **C6. `from_dispatch`.** A study can take another study's finished dispatch, which may have come from a project network that has since changed or was never verified. Refuse if that source run already reads stale because of its network, and carry its "not verified" mark into the new run. If this needs an engine change, agree it with GK A or file it as a named follow-up. Do not leave it silent.
> - **C7. Bind the check to the file.** Record the verdict with the sha256 of the `network.nc` it judged. If the run's own `network_sha256` differs, a save landed in between, so refuse with "try again".
> - **C8. Runs finished before this change.** I do not accept point 4 as written. A campus run already made on a kept dispatch digested the current `network.nc`, so `_stale` answers False, and the investment case, scorecard and PSS/E and PowerFactory exports go on reading it as current. A finished run with no recorded verdict must say "made before solves were checked: not verified" in the campus state and the planning status, and must not be called current. Do not turn it into `stale: True`: that would show a false "Out of date" on every existing project (the reasoning of FP-OLD-1). Do no hashing on the poll. If showing it needs a frontend line, add it here; "no frontend file" does not hold if the user cannot see the mark. The exports and the investment case carry the same note, or you file that part as a named issue.
> - **C9. No false refusals.** A wrong refusal blocks work, which is worse than a wrong label. Test real solve, save and start as accepted on: a single-period project, a multi-period project, uploaded series longer than the snapshots, the data-centre template with its sidecars, and a project solved by the queue. Also accepted: a finance-only edit, an edit undone, and an older recipe.
> - **C10. Chat.** `planned_dispatch_source` also runs in the edit card and in `gridspine_readback.py`. The card may refuse. The read-back must not re-judge the solve or load the network again, so split the freshness check from the planning. Check that the kind survives `_as_card_refusal`.
>
> **Tests:** drive the routes and the queue, not only the helper. Include one mutant per call site and one per C2 case. "Byte-identical to master" applies to result tables; the manifest gains the verdict, so check that its existing readers accept the extra field.
>
> **Size:** if this passes about 1,500 lines, split it: PR 1 is the shared reader, C3 and the start gates; PR 2 is C8 and its display. Issue 08 comes after PR 1 as its own plan.
>
> Send me the PR number and full head sha when it is ready.
