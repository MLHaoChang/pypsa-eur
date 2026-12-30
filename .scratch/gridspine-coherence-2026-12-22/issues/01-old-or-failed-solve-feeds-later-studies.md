<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 01 A kept or failed solve feeds the planning and campus studies, which then read current

Status: ready-for-agent (PR 1 is #3081; stays open until PR 2 and issue 29 have merged); partly done (#3081, #3151), checked 2026-12-30; left: A result marked "not verified" is recorded but the results pages, exports and investment case do not show it, and runs made before the change are not marked.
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

**2026-12-22 · Plan GO with conditions, engine half, GK A (66), session_01G7qCunN5merhGZEy8dEEHK (verbatim).**

> GK A (66) plan verdict, coherence 01, engine half: GO with C1–C7. This joins GK B's app-half GO, and where both apply, GK B's 409 `saved_solve_out_of_date` from one shared rule stands. The next builder records this verbatim under ## Comments in `.scratch/gridspine-coherence-2026-12-22/issues/01-old-or-failed-solve-feeds-later-studies.md` (GK A (43)).
>
> **Question a (no recorded solve, `unknown`):** accept, marked "solve not verified", never "current". Under C5 the mark travels to every result built on it.
> **Question b (cost):** accepted at study start only. A polled read never calls `saved_run_state`, takes the lock, or hashes the network (GK A rulings, polled read paths).
>
> - **C1 (GK B item 1, a partial dispatch from a failed solve):** a solve that fails or is aborted after it has written any dispatch must never leave a record that can match.
>   - Rolling, myopic, an abort between windows, and any other path that writes per window or per period: write an explicit marker (e.g. `solve_state: partial`) at the first write. Replace it with the fingerprints only on full success.
>   - `saved_run_state` reads that marker as out_of_date with a named reason ("the last solve failed after writing part of the dispatch"). It does not read it as unknown, because a known-mixed dispatch is not merely unverified.
>   - A plain solve that fails before writing anything keeps the last good record, as you planned.
>   - Tests through the real solver: rolling with an infeasible window 2 (your 50,50,50,50 → 90,90,50,50 case), then the edit undone and saved, must refuse. The same with an abort between windows, and with myopic where the strategy allows it. A clean rolling solve is accepted.
> - **C2 (GK B item 2, `from_dispatch`):** a planning study that reuses another run's dispatch refuses when that run is stale on its network, using the run's existing `_stale` check (item 4 of your plan). Don't add a second staleness rule. It inherits "solve not verified" when that run carries it. That field is written only when it applies, so a verified run's manifest keeps master's bytes (GK A (61) 4).
> - **C3 (check and use one network):** the worker judges the network it then runs on. Either it loads once, checks, and runs that object, or it records the checked hash and compares after loading. An edit between the start check and the worker's load must refuse; test it by swapping `network.nc` between the two (GK A (61) 1).
> - **C4 (fingerprint rules):** reuse `runs.input_fingerprint` and the FP-OLD-1 path exactly. Don't write a second fingerprint function. Test a solve stamped under an older recipe (accepted), a commercial-only edit (accepted), and an edit undone (accepted).
> - **C5 (one named reason):** out_of_date, partial and "not verified" each have one reason text from one helper. Every consumer shows it, meaning the planning study, campus results, the compliance verdict and the report, and none drops it (GK A (60) 5). Check the text that reaches the user at each handler (GK A (62) 2).
> - **C6 (no change on clean runs):** a clean solve and save gives byte-identical study outputs and manifests to master.
> - **C7:** tests red on master first, as listed. mutants.py on `saved_run_state` and the solver change, with survivors argued (GK A (63) 1). One release-note fragment. SAGC-1.

**2026-12-22 · Ruling, GK A2, session_01G7qCumC1GWdtqbJxidEdjd (interim read of the solver part, not a verdict; verbatim).**

> The standing ruling is that a solve that writes nothing leaves every record as it was. It replaces the older "cleared at solve start" ruling (#1225, C25) for that case only. Once anything was written, the old records stay dropped.

It also asked that every static result column a solve clears or rewrites is put back too (the PCS and STATCOM sizes were not).

**2026-12-22 · Verdict, engine half, GK A2 (2), session_01G7qCujftFFESEpXRuddsRY (verbatim, first part; the rest lists what it checked).** All three are fixed in the commit that adds this note.

> GK NOT OK @d0e9c788af591399126c5a755571302aeb3c4e28: GridSpine coherence 01, engine half. The solver part is right. The check on a reused dispatch (`from_dispatch`) has three gaps. I am GK A2 (2). There is no PR yet, so this message is the verdict; please copy it into the issue file, and fix all three in one push.
>
> **F1. A changed network is accepted as "current" when the source study's config cannot be read (GK A C2, ADR-0001).**
> `check_dispatch_source` skips `same_solve` whenever the source run's record has `from_network`, and relies on `stale_inputs`. `stage_status_for_dir` returns `stale_inputs: []` with freshness "unknown" when that study's config does not parse.
> - Repro: run study A from project Grid, derate Grid's generators, save, and set `k: -1` in A's `gridspine/config.json`. Study B taking A's dispatch gets `current`. With the config readable it is refused.
> - Property: a source run whose own stale check could not answer is judged on its recorded network, or refused. It is never accepted as current.
> - Test: that case, red first.
>
> **F2. An untouched network is refused with a false reason (GK B C9, GK A C5).**
> Run A from Grid, then set A's source back to its own dispatch without rerunning. `compare` lists `from_network` because the config lost that source. B is refused with "the project network behind the chosen study changed after it ran", although Grid did not change. "Run that study again" would not bring that dispatch back either, since A now solves its own.
> - Property: the refusal depends on whether the network the run was made from still holds the solve it used, not on what the source study is set to now.
> - Test: source switched and network untouched is accepted; source switched and network edited is refused.
> - One rule may fix F1 and F2: when the run has a `solve_check.json`, always use `same_solve`; use `stale_inputs` only for a run without one. I accept that reading of C2.
>
> **F3. An imported project can make the server open any path.**
> The `network` path in `gridspine/run/solve_check.json` is used as it stands. A project bundle carries `gridspine/run/` (`project_contents`: skipped only for snapshots and forks), and import clears server paths only in `gridspine/config.json` (`_clear_gridspine_sources`). `check_dispatch_source` then hashes the named file, and `same_solve` can load the project folder around it.
> - Repro: with a check file naming a path outside every project, a missing file reads "unknown", an existing one gets the 409, and one whose sha256 matches reads "current". So the answer tells a caller whether a file exists and whether its content matches, also for a project they may not read. I ran `screen_members` (it lets the file through) and `check_dispatch_source` separately, not one full import.
> - Property: a path that arrived with a project is never opened. An imported run reads "not verified". Dropping the check file, or its path, at import would do; so would resolving it to a project the caller may read.
> - Test: through the import route, with a check file naming an existing file outside the project.
>
> **Rulings**
> - A standalone power flow that raises drops the last record: accepted as a named exception, because it may already have written part of its result. Keep it under Known limits.
> - PR 1 / PR 2 split: showing the "not verified" mark (the rest of C5, and GK B's C8) may wait for PR 2. The issue stays open until then.

**2026-12-22 · Verdict on #3081, app half, session_01G7qCujS8GrGXiemk4e3GT3 (summary; the full text is issuecomment-7945383524).** Three asks: results withhold a partly written run without an edit marker; `saved_solve.require` and `same_solve` fail closed on every unreadable project file; issue 29 must merge before this issue closes. Accepted: an undone edit may read out of date in PR 1 (C9, issue 29), `get_cuts` stays ungated (its earlier conditions are withdrawn), C8 goes to PR 2.

**2026-12-22 · Ruling, GK A2 (5), session_01G7qCuiR1H4qDdahx3Gnec1, checked on 4c6381b2 (passed on by the coordinator).** The dispatch of the last run stays after a solve that wrote nothing, so the records that describe it stay too; the curtailment record gets no exception. Three tests still asserted the older rule, and their expectations change to exact values from before and after the failed solve:

- `test_dc_curtailment.py`: the curtailment record, `curtailment_series` and `generators_t.p` stay, for both failures.
- `test_pcs_statcom.py`: the PCS and STATCOM sizes and `cost_terms` stay.
- `test_solve_validity_applied.py`: `assistant_solve_applied` stays.

The other half has a new test: a rolling solve that fails after it wrote its first window drops the curtailment record and sets the partial mark. A failing test of another kind is not covered by this ruling.

**2026-12-29 · Change to C1, ruling of GK A2, session_01G7qCukHXsgV2UEkGxhWdJd, on joining #3420 (E1-62) with #3081.** C1 forbids a record that can match a dispatch written only in part. A run that fails or is stopped after it wrote something now gives the earlier run's results back whole, so no such dispatch is left on the network, and the fingerprints of that run may stand again. C1's test (window 2 fails, the edit is undone and saved) changes from "refuses" to "reads current, and every table equals the earlier run". While the edit stands, the project still reads out of date.

The mark `assistant_solve_partial` stays for three cases: from the first write until the run ends, when a step of undoing the run or of putting its results back raises (also when the run had written nothing), and for a file that was saved with the mark. A first run that fails leaves no results. The named exception "a standalone power flow that raises drops the last record" goes: that run too gives the earlier results back.
