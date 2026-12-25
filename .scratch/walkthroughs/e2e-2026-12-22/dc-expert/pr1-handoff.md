# Hand-off: "Expert reads the study's own solve"

## PR 1 (finding 08, and the FMECA and COPT half of 02): branch `claude/expert-readers-served-solve`

Built, with UX (59)'s points on the Monte Carlo notice: the new "no record" sentence, either sentence only when a Monte Carlo and a COPT result are both on the page (`McPanel.tsx`), and pictures with the notice and the table in one view. The PR's body holds the mutant results, the readers' table and the known limits. Reviewer answers are verbatim under `## Comments` in issues 02 and 08.

### State (2026-12-22, fifth hand-off)

The fixes for all verdicts on `ebe2dba9` are on the PR branch, merged with master `05ac647b`. Reviewers, checks and mutant results are in the PR's body and comments. Left: the reviewers' OKs on the new head, green CI, then `ready for batch <full sha>` to the merge lead. Reviewer ids: `docs/agents/coordinator.md`, or the latest comment on the PR.

Agreed: the staged FMECA (`claude/staged-fmeca-per-period`) and #3085 merge in the order they are approved and green; "Left out" line, then its period line, then RamSummary, the same in the xlsx and the report. The reliability engine fixes (`claude/reliability-engine-fixes-1`) merge after #3085.

After it: issue 34, plan first to GK A; then PR 2 and PR 3 below.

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
