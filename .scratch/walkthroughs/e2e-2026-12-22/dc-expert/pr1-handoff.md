# Hand-off: "Expert reads the study's own solve"

## PR 1 (finding 08, and the FMECA and COPT half of 02): branch `claude/expert-readers-served-solve`, no PR yet

Built and pushed: see `pr1-body-draft.md`. Reviewer answers are verbatim under `## Comments` in issues 02 and 08.

### Left to do, in order (2026-12-22, third hand-off)

The Monte Carlo part is built and committed with its pictures. No PR is open and no review has been asked for.

0. **UX (59)'s answer on the Monte Carlo notice, before anything else (it changes code).** GO, with these points:
   - Open: the "no record" sentence becomes "The last Monte Carlo run does not record which state of this network it was made on, so its figures cannot be compared with the COPT screening's. Run it again to compare them." (`SOLVE_NOTES["mc"]["unknown"]` in `study_solve.py`).
   - Open: show either sentence only when a Monte Carlo result and a COPT result are both on screen; with no COPT result, keep the existing "edited" line if it applies. `McPanel.tsx` does not check for the COPT yet.
   - Open: pictures of both notices, light and dark, each with the comparison table in the same view (`mcShots` in `shoot.mjs` takes them apart today); the "no record" ones need the new sentence.
   - Built: no sentence while a run is going (`solve_match` answers None); the alignment tooltip dropped from both headers and every metric cell (the test checks both headers and the COPT cell: add the other two rows); the amber sentence and the row names; the same sentence in the chat and the report.
   - UX wants the PR's number and full head sha when it is open.
1. **Mutants on the Monte Carlo part** (`scripts/coord/mutants.py <src> pypsa-gui/backend/tests/test_mc_reads_study_solve.py --base d21e7938`). `mc_loop_runner.py` is complete: 8 mutants, 6 killed, 2 survivors on the location gate. `study_solve.py`: 14 of 16 seen, 2 survivors. `study_state.py`: 6 of 9 seen, none survived. All four survivors were applied by hand and fail in the test files the body names. Still to run: the rest of those two, then `adequacy/campaign.py`, `reports/evidence.py`, `adequacy/study_report.py`, `adequacy/portfolio.py`, `routers/results.py`. The run needs a clean tree, so use a separate worktree. Then replace `MUTANTS_MC` in the body.
2. **`scripts/coord/prepush.sh` in full on the final head.** Not run on this head, nor finished on any earlier one. Don't edit while it runs. Run by hand on this part so far, all passing: `test_mc_reads_study_solve`, `test_adequacy_reads_study_solve` (the real study test included), the MC endpoint, abort, sampled-fleet, portfolio, link-supply, revision-capture, RAM-input, maintenance-store and `test_*evidence*` files, `tsc`, and the McPanel and LeftOutLine vitest files. The `test_*campaign*`, `test_*study_report*` and `test_studies_off_shared_lock` files pass too.
3. **Open the PR** from `pr1-body-draft.md`: set the `Session:` line to your own id, check the line numbers. Then ask GK A, the app gatekeeper, UX (with the pictures) and the coordinator (`review <pr>: second pass`).

Trial merge with master (P5, 2026-12-22, `be6b0141`): merged clean; `tsc`, `ChatPanel.manifest`, `LeftOutLine`, `McPanel`, `test_tool_error_kind_manifest`, `test_report_chapters*` and `test_mc_reads_study_solve` pass on it. Repeat if master moved. The P5 check that a report saved on master stays current is `test_a_report_saved_before_the_stamp_stays_current`.

### To tell the reviewers

- GK A: every solve of the user's own is named "live", so a Monte Carlo run or a sweep made before Run LOPF, with no edit and no study, still reads as the same solve. It is so on master too; it is in the body's known limits. M4 may read as asking for more, so ask.
- GK A: M4's "never a match" and P5's "stays current" pull apart for a run from before the stamp. The sentence is shown, but the report's hash leaves it out.
- UX (59): the sentence replaces the "edited" line in the panel's notice slot; it does not repeat above the table, where only the row's name changes.
- mp-code-review ran on this part: the context is now read inside the lock, the report's Monte Carlo section gets the sentence, and the fleet test compares both ways. Left: `snapshot` answers a 15-value tuple.

### Done since the first hand-off

- The contingency sweep, GK A (66)'s option (a): `start_fmea_sweep` reads through `read_pair`; the record carries `solve_source`; rows of another solve are set aside with a sentence (`SWEEP_SET_ASIDE`). The live test compares the sweep's link outages with the study's, and was red without the fix.
- The app gatekeeper's P2 (every figure compared), P3 (`asset_label` and a shared case table) and P4 (issue 33).
- The Expert failure-mode table had no height on a long page (also on master); fixed with `shrink-0`.
- Pictures `mc-*` (`MC=1`, with the backend's "unknown" sentence in `UNKNOWN`) and `sweep-set-aside-*`. `SWEEP=1` on `shoot.mjs` makes them. A fresh container needs an admin with a workspace: `tools/bootstrap_super_admin.py`, then `tenancy_service.ensure_personal_org`.
- No file overlaps with #3056 or with master as of 2026-12-22 06:01Z.

### Reviewers and ids now

GK A (69) session_01G7qCumcsyvQK4kVA28TtBb (replaces 68; the GO with M1-M6 and V1-V7 stands, as one PR; send it the full sha); app gatekeeper session_01G7qCuj58xxitCv2Lmqf1Hd; UX (59) session_01G7qCunjy9oL7wbeRWj5SV8 (replaces 58; its 8 plan points stand, and it wants the pictures); Merge lead (2) session_01G7qCuixbp3yC9TzrepRJZs. No OK has been given on any head yet.

### Settled

- UX: two finished backend sentences and "Show all"; once per page; label names ("Genset new"). The FMECA section hides its line when the FMEA tab already shows it.
- GK A: `mw_component_refused` is accepted for a unit with no size; the Monte Carlo panel does not repeat the line; the common-cause refusal stays as it is.
- Reopening a project loses the held solve, so the line cannot show then: template-e2e issue 71, known before this PR.
- mp-code-review was run on `6cbc4001`. Fixed: the report chapters, the sweep finishing in place, the aborted sweep with no rows, solver noise and large sizes. Left: `/copt` answers 204 with no line when no unit is left; `read_pair` repeats the retry loop of `network_read.ctx_read`; the names `Pair` and `read_pair`.

### Traps

- In the tests, `install_network` clears the project's solver state, and after the first request the test thread's active context is another one: pass the context to `dirty_state.bump_revision(ctx)`.
- Pictures: `shots/left-out/shoot.mjs`, with a new `PROJECT` name for each full run; start the API and Vite by hand. The committed pictures are current.

## PR 2 (finding 02): the capacity tables

`GET /results/capacity`, its hook, and Capacity expansion, Dispatch and Storage cycling. The app gatekeeper's conditions A1 to A10 are verbatim in issue 02 under `## Comments`. Start after PR 1 merges, on its own branch.

## PR 3 (finding 07): the equipment schedule

Owner decision EQUIP-SCHED-1, in issue 07: the schedule lists what the study bought, with number, rating and price from the Investment table and the calculated requirement as the reason; without the investment step it shows the calculated sizes and says so. It needs its own plan check with GK A, and #3037 touches the same readers.
