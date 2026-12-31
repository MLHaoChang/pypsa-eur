# claude/real-starts (PR #3416, E1-30 part 2)

Builder until 31 December: `session_01G7qCumW1EjKMH9VUN6b8zK` (UVN6b8zK), closed in the owner's wrap-up. The taker is named in `.scratch/handover/work/UVN6b8zK.md` on `claude/merge-batches-list`.

## State

- Head 5b86b274 plus this note. Master is not merged in since the branch's base cf449f89; merge master only when the merge lead names the commit.
- Built since 0823886e: every ask of Finance, of both engine gatekeepers and of the second pass on 0823886e, and the asks of UX, Finance and Security on be05bbc9. The PR text lists them under "After the reviews of 31 December".
- Asked on 5b86b274: engine gatekeeper (GK A2, one reading with the four asks), second pass (18), Finance (verdict comes with the table), Security, UX. Security's OK and UX's verdict were on be05bbc9 and need the renewal.
- Checks on the head: the affected test files, tripwires, template names, parity fixture. Prepush: all steps pass or are cut at 600 s without a failure, except `Prices.test.tsx`, which timed out at 5 s while other long runs shared the machine; it passes alone and is not touched here.
- This head does not hold #3560 (the merge lead asked that nobody joins it). A local attempt that joined it showed one clash of meaning: #3560 refuses to age a network whose solve is marked `stopped_early`, and the concentrator's plan with real starts stops at its time limit. Decide with the engine gatekeeper when #3560 lands; ammonia and the concentrator then need solving again.

## The eight examples, head be05bbc9 against master cf449f89 (HiGHS 1.16.1, four cores)

Six are the same to the cent on both sides (plan, site as it stands, NPV before and after tax, NPV without end value): `eh_datacenter`, `eh_datacenter_staged`, `eh_h2_hub`, `eh_h2_hub_staged`, `eh_microgrid`, `eh_microgrid_staged`. None has a plan with real starts, so none states a precision.

| | master | head |
| --- | --- | --- |
| Ammonia, plan cost | 124,500,486 | 126,541,229 |
| Ammonia, site as it stands | 198,491,108 | 201,949,046 |
| Ammonia, NPV before / after tax | 58,216,518 / 38,118,194 | 59,315,855 / 38,399,499 |
| Ammonia, NPV before tax without end value | 41,306,482 | 40,569,488 |
| Ammonia, stated precision | none | 27,383 |
| Ammonia, plan solve | 45 s | 183 s |
| Concentrator, plan cost | 185,374,833 | 186,309,390 |
| Concentrator, site as it stands | 274,516,395 | 274,798,820 |
| Concentrator, NPV before / after tax | 68,005,692 / 45,625,178 | 67,500,045 / 45,233,601 |
| Concentrator, NPV before tax without end value | 50,085,216 | 49,520,019 |
| Concentrator, LCOE (nominal) | 70.03 | 70.14 |
| Concentrator, stated precision | none | 418,804 |
| Concentrator, plan solve | 70 s | 3,638 s, stopped at its time limit |

Against the table in the PR text (measured on an older master): ammonia's plan is 11,019 lower and its site 7,200 higher, the concentrator's plan 263,642 higher and its site 8,033 lower; all inside the stated precision. The concentrator's run shared the machine with three other long runs, so the solver held a worse plan when its hour was up. Coordinator and Finance know.

## Next steps

1. Measure the concentrator once more, alone on a quiet machine, and read both reached gaps from the solve records (Finance asks for them, and for "stopped at its limit" per solve). Then renew the tables in the PR text and in `.scratch/real-starts/nine-examples.md`. The script was an untracked test: for each template `H._solve` and `H._h2_case` from `tests/test_eh_staged_hubs.py`, then `run_case`, printing the two objectives and the metrics.
2. Collect the verdicts, then `scripts/coord/premerge.sh 3416` and "ready for batch" to the merge lead.
3. Mutants were run on the lines new since 0823886e for `solve_validity.py`, `starts_flags.py` and `real_starts.py`; the PR text says what survived and why. A rerun on this head after the last tests were added was not done. `solver_service.py` and `sizing_loop_runner.py` were not run: their tests are live solves.
4. UX, can wait: plain words for "infeasible" and "time_limit" in the two progress lines of the solve.

## Known limits

- A solve with held reserves that stops at its time limit is not tried again without the reserves.
- On a plan that runs into its time limit, the cost depends on the machine's speed, inside the stated precision.
