# Hand-off: "Expert reads the study's own solve"

## PR 1 (finding 08, and the FMECA and COPT half of 02): branch `claude/expert-readers-served-solve`, no PR yet

Built and pushed: see `pr1-body-draft.md`. Reviewer answers are verbatim under `## Comments` in issues 02 and 08.

### Left to do, in order (2026-12-22, second hand-off)

1. **The Monte Carlo run reads the study's solve too (blocks; not started, no code written).** The app gatekeeper's P1; GK A (68) gave a GO for option (a) with conditions M1 to M6, verbatim at the end of issue 02.
   - Code read so far: the whole snapshot sits in one `with PyPSAService.get_lock():` block of `start_mc` (`services/adequacy/mc_loop_runner.py`), which reads `n`, `solver_state["solver_config"]` and `solver_state["last_reserve_margin"]`. The mutation lock is an RLock. `start_fmea_sweep` shows the pattern: `read_pair` with a callback that also returns `study_solve.solve_name(...)`.
   - The study's own side results are in `fallback()["state"]`, so its `last_reserve_margin`, if it has one, is there. `portfolio_block` already compares the margin's fingerprint with the network's.
   - `sweep_of_another_solve` reads a record with no `solve_source` as matching; M4 wants "not known" for the MC.
   - `elcc.elcc_candidates(n, cfg)` builds its own fleet through the same `link_supply` calls as the run.
   - Consumers found by search: `routers/results.py` `get_mc`, `services/chat_tools.py` (`"mc": "get_mc"`), `services/reports/evidence.py`, `services/run_evidence.py`, `McPanel.tsx` `EngineComparison`. Not checked: whether the workbook shows the MC.
   - Take the MC and the candidates out of issue 32 and out of the body's reader table when done.
2. **Size.** `pypsa-gui` is at 1,545 added lines before this part. GK A wants to hear, with the coordinator, before a split; if split, the MC part merges first or together.
3. **`scripts/coord/prepush.sh` in full on the final head.** Not finished on any head: ruff, tsc and every contract step passed at the commit before `7da5417c`; the mapped backend tests were stopped each time because the code changed. Do not edit while it runs.
4. **Mutants** on the MC part, and the trial merge with master again: `test_tool_error_kind_manifest.py`, `ChatPanel.manifest.test.tsx`, `test_report_chapters`, `LeftOutLine.test.tsx`, `tsc` (the app gatekeeper's P5; the first two passed on a trial merge before the last commits). P5 also asks for a check that a report saved on master for a project without a study stays current. List them in the body.
5. **Open the PR** from `pr1-body-draft.md` (set the `Session:` line to your own id, refresh line numbers), then ask for the reviews.

### Done since the first hand-off

- The contingency sweep, GK A (66)'s option (a): `start_fmea_sweep` reads through `read_pair`; the record carries `solve_source`; rows of another solve are set aside with a sentence (`SWEEP_SET_ASIDE`). The live test compares the sweep's link outages with the study's, and was red without the fix.
- The app gatekeeper's P2 (every figure compared), P3 (`asset_label` and a shared case table) and P4 (issue 33).
- The Expert failure-mode table had no height on a long page (also on master); fixed with `shrink-0`.
- Pictures `sweep-set-aside-*`. `SWEEP=1` on `shoot.mjs` makes them. A fresh container needs an admin with a workspace: `tools/bootstrap_super_admin.py`, then `tenancy_service.ensure_personal_org`.
- No file overlaps with #3056 or with master as of 2026-12-22 06:01Z.

### Reviewers and ids now

GK A (68) session_01G7qCujgWwziEJA7eXPLJ1h; app gatekeeper session_01G7qCuj58xxitCv2Lmqf1Hd; UX (59) session_01G7qCunjy9oL7wbeRWj5SV8 (replaces 58; its 8 plan points stand, and it wants the pictures); Merge lead (2) session_01G7qCuixbp3yC9TzrepRJZs. No OK has been given on any head yet.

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
