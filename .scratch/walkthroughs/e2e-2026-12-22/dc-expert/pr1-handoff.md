# Hand-off: "Expert reads the study's own solve"

## PR 1 (finding 08, and the FMECA and COPT half of 02): branch `claude/expert-readers-served-solve`

Built, with UX (59)'s points on the Monte Carlo notice: the new "no record" sentence, either sentence only when a Monte Carlo and a COPT result are both on the page (`McPanel.tsx`), and pictures with the notice and the table in one view. The PR's body holds the mutant results, the readers' table and the known limits. Reviewer answers are verbatim under `## Comments` in issues 02 and 08.

### State (2026-12-22, fourth hand-off): #3085 is open at `ebe2dba9`; the fixes for all verdicts are on `claude/expert-readers-served-solve-wip`, not on the PR branch

Verdicts on `ebe2dba9` (all are comments on the PR): app gatekeeper OK; GK A NOT OK (five asks); second pass NOT OK (three asks); UX NOT OK (four asks). Every ask is built on the `-wip` branch:

- GK A 1: `_study_result` leaves `solve_source` out of a run's evidence when it is "live"; `test_lg13c_refused_basis_readers` passes with its pinned hash. `test_lc41_d13_panel_stale_banner` matches the banner with its `note`.
- GK A 2, second pass 1, UX 4: `study_solve.NOT_LOADED` in the "Left out" place of the COPT, the FMECA and the live FMEA rows. A Monte Carlo run keeps `left_out` on its record; the panel shows it when there is no COPT result, and the report must say it. The real study test saves, evicts and activates.
- GK A 3, second pass 3: four tests; each guard removed by hand makes its test fail.
- GK A 4 and 5, second pass 2: issues 34 (major) and 35, and the corrected comment in template-e2e 71.
- UX 1: `RamSummary` says "The last study has no expected shortfall figure." when a study has results without one. UX 2: `stale_note`. UX 3: two sentences in `margin_missing`.

### Left to do, in order

1. Run on the head of `-wip`: `PREPUSH_MAPPED_CAP=5400 PREPUSH_RANDOM_ORDER=0 scripts/coord/prepush.sh` (about 65 minutes), and `scripts/coord/affected-tests.py --wait` (310 files; it maps the two tests GK A found, which the prepush does not). Neither has finished on this code. `test_harness_engine_loops.py` is slow (GK A's 500 s limit was too short). Don't edit while they run.
2. Mutants on the lines since `ebe2dba9` (`--base ebe2dba9`): `study_solve.py` against `test_adequacy_reads_study_solve.py` (first 7 of 24 seen, all killed), then `mc_loop_runner.py`, `study_report.py`, `evidence.py`, `run_evidence.py` and `routers/results.py` against `test_mc_reads_study_solve.py`.
3. Fast-forward the PR branch to `-wip` and push once. Then set the PR body from `pr1-body-next.md` (check its line numbers, its Size figures and its prepush paragraph; put your own id on the `Session:` line), delete that file in the same push, and delete the `-wip` branch.
4. Subscribe to #3085 and ask for the same new head: GK A (73) session_01G7qCujQa1YKCu7idUBQATp; the app gatekeeper session_01G7qCuitbhQ5A6fJ7g8JAzu (its OK does not carry, the app surface changed); UX (62) session_01G7qCum11ivHsjzFJHurVju; the second pass session_01G7qCunL5iSbRnMn7gMc4go. Security is not needed: no project file is read.
5. `premerge ok <sha>` to the merge lead session_01G7qCuixbp3yC9TzrepRJZs when all are current and CI is green.

Agreed with session_01G7qCunoXThFk47GmjBbKxZ (`claude/staged-fmeca-per-period`): whoever is approved and green first merges first; "Left out" line, then its period line, then RamSummary, the same in the xlsx and the report. Tell it that `RamSummary.tsx` changed here.

### To tell the reviewers

- GK A: every solve of the user's own is named "live", so a Monte Carlo run or a sweep made before Run LOPF, with no edit and no study, still reads as the same solve. It is so on master too; it is in the body's known limits. M4 may read as asking for more, so ask.
- GK A: M4's "never a match" and P5's "stays current" pull apart for a run from before the stamp. The sentence is shown, but the report's hash leaves it out.
- UX (59): the sentence replaces the "edited" line in the panel's notice slot; it does not repeat above the table, where only the row's name changes.
- mp-code-review ran on this part: the context is now read inside the lock, the report's Monte Carlo section gets the sentence, and the fleet test compares both ways. Left: `snapshot` answers a 15-value tuple.

### Done since the first hand-off

- The contingency sweep, GK A (66)'s option (a): `start_fmea_sweep` reads through `read_pair`; the record carries `solve_source`; rows of another solve are set aside with a sentence (`SWEEP_SET_ASIDE`). The live test compares the sweep's link outages with the study's, and was red without the fix.
- The app gatekeeper's P2 (every figure compared), P3 (`asset_label` and a shared case table) and P4 (issue 33).
- The Expert failure-mode table had no height on a long page (also on master); fixed with `shrink-0`.
- Pictures `mc-*` (`MC=1`, with the backend's "unknown" sentence in `UNKNOWN`, one file for the notice and the table) and `sweep-set-aside-*`. `SWEEP=1` on `shoot.mjs` makes them. A fresh container needs an admin with a workspace: `tools/bootstrap_super_admin.py`, then `tenancy_service.ensure_personal_org`.
- No file overlaps with #3056 or with master as of 2026-12-22 06:01Z.

### Reviewers and ids now

GK A (69) session_01G7qCumcsyvQK4kVA28TtBb (replaces 68; the GO with M1-M6 and V1-V7 stands, as one PR; send it the full sha); app gatekeeper session_01G7qCuj58xxitCv2Lmqf1Hd; UX (59) session_01G7qCunjy9oL7wbeRWj5SV8 (replaces 58; its 8 plan points stand, and it wants the pictures); Merge lead (2) session_01G7qCuixbp3yC9TzrepRJZs. Their OKs are comments on the PR.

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
