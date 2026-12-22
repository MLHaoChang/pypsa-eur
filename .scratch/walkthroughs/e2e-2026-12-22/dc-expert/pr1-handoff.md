# Hand-off: "Expert reads the study's own solve"

## PR 1 (finding 08, and the FMECA and COPT half of 02): branch `claude/expert-readers-served-solve`, no PR yet

Built and pushed: see `pr1-body-draft.md`. Reviewer answers are verbatim under `## Comments` in issues 02 and 08.

### Left to do, in order

1. **The contingency sweep (GK A blocks on it; not started).** A sweep run after a study copies the live network, where the built unit has no size, so `/results/fmea_modes` ranks its link outages beside generator outages from the study's solve. GK A's preferred fix (a): when `study_solve.fallback()` answers, the sweep copies the study's network, through the same helper and freshness check as the other readers. Its option (b): withhold the live-network rows with one named reason from the V1 helper, and a test that asserts no mixed ranking. The PR body must name the option taken.
   - The reads are `n` and `cfg` in `services/adequacy/fmea_sweep_runner.py` `start_fmea_sweep`; the worker copies `n` in `private_study.enter_private_study`.
   - Take the network and the config from the same `fallback()` answer (V2).
   - Not checked: whether the held study network still carries value-of-lost-load slack units (`__voll_…`), which the sweep's own solves add again.
   - Then update the "Known limits" and the `start_fmea_sweep` row in the PR body, and take the sweep out of issue 32.
2. **Checks that did not finish on the head:**
   - `scripts/coord/prepush.sh`: only ruff passed on the head. `tsc` passed when run by hand on the same frontend code. The mapped tests never completed.
   - `scripts/coord/mutants.py ... --budget` on `study_solve`, `copt_endpoint`, `ram_inputs`, `fmea_sweep_runner`, `views_adequacy`, `copt_calculations`, `routers/results` and `reports/chapters`, against `tests/test_adequacy_reads_study_solve.py`. An earlier partial run left four survivors; each now has a test, but the mutants were not rerun: `copt_endpoint` sweep status, `copt_endpoint` second operand of the `SERVED_KEY` check, `study_solve` record status in `_token`, `study_solve` `dispatch_status` in `left_out`. Put the result where the body says `@@MUTANTS@@`.
   - `test_tool_error_kind_manifest.py` and `ChatPanel.manifest.test.tsx` on a trial merge with master (GK A). Both pass on the branch.
   - The live-solve test passed before the last code changes; run it again. `test_results_workbook_experiments` and `test_tool_fragments` passed (153), also before them.
3. Refresh the line numbers in the body's reader table, open the PR, then ask for the reviews: GK A (engine), the app gatekeeper session_01G7qCuj58xxitCv2Lmqf1Hd (wants the PR number and the full SHA), UX 58 (the line). Send the coordinator `review <pr>: second pass`. `premerge ok <sha>` goes to the merge lead, session_01G7qCumuWMef6M2NmvCC2mN.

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
