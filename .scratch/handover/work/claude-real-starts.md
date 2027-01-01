# claude/real-starts (PR #3416, E1-30 part 2)

Builder: `session_01G7qCumW1EjKMH9VUN6b8zK` (UVN6b8zK). On 31 December 21:15Z it handed the concentrator's long run to another runner (see the last section); nothing else is open with it.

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

## The concentrator's long run: lost, to be run again by another runner (31 December 21:15Z)

Finance asked for `eh_concentrator_staged` alone on a machine: the plan's cost, bound and gap after one hour (the app's limit) and after up to six hours, and the NPV at both.

What happened: the run started at 15:53Z on the builder's machine and its log stops 361 s later; the machine was restarted since (uptime 0 minutes at 21:12Z), so the cause is not known. It was not started again, on the coordinator's word.

What is known, code head 5b86b274 (this branch), HiGHS 1.16.1, 4 cores:

| When | Plan cost (best plan found) | Bound | Gap | Machine |
| --- | --- | --- | --- | --- |
| 324.5 s | 186,309,390.00 | 185,855,041.20 | 0.24 % | alone (the lost run) |
| 3,638 s, stopped at the app's limit | 186,309,390 | not kept | precision stated by the case: 418,804 EUR | loaded (the earlier run, table above) |

So the best plan of the first six minutes is the plan the loaded run still held after one hour; what a longer run changes is not measured. NPV of that plan: 67,500,045 before tax, 45,233,601 after tax (master cf449f89: 68,005,692 and 45,625,178).

How to run it again, from `pypsa-gui/backend` with the GUI's Python, nothing else on the machine. Save the script below as `tests/test_zz_six.py` (do not commit it there), then:

```
TID=eh_concentrator_staged LIMIT_S=0 SOLVER_LOG=<dir>/conc_1h.solver.log python -m pytest -p no:cacheprovider -q -s -rf tests/test_zz_six.py > <dir>/conc_1h.log 2>&1
TID=eh_concentrator_staged LIMIT_S=21600 SOLVER_LOG=<dir>/conc_6h.solver.log python -m pytest -p no:cacheprovider -q -s -rf tests/test_zz_six.py > <dir>/conc_6h.log 2>&1
```

`LIMIT_S=0` keeps the app's one hour; any other value is stored as the project's own `mip_time_limit_s`. The solver log has the seconds in its first column; the lines that start with S, M, G and F in the other log carry the solve's state, the costs, the reached gaps and the finance case.

```python
"""One example alone, with the plan's time limit from LIMIT_S (0: the app's own hour); the solver's log with seconds."""

import os
import queue
import threading
import time


def test_six(reset_backend, monkeypatch, tmp_path):
    from services.finance.engine import run_case
    from services.finance.packs.base import load_pack
    from services.pypsa_service import PyPSAService
    from services.solver import real_starts as RS
    from services.solver_service import run_simulation
    from tests import test_eh_staged_hubs as H

    tid, limit, out = os.environ["TID"], float(os.environ["LIMIT_S"]), os.environ["SOLVER_LOG"]
    n, cfg = H._open(tid, monkeypatch, tmp_path)
    if limit:
        cfg.mip_time_limit_s = limit  # the project's own limit, as a user sets it in Solver settings
    q, stop, t0 = queue.SimpleQueue(), threading.Event(), time.time()

    def drain():
        with open(out, "w") as f:
            while not stop.is_set() or not q.empty():
                try:
                    item = q.get(timeout=1)
                except queue.Empty:
                    continue
                f.write(f"{time.time() - t0:8.0f}\t{item}\n")
                f.flush()

    thread = threading.Thread(target=drain, daemon=True)
    thread.start()
    state: dict = {}
    status, cond = run_simulation(cfg, n, PyPSAService.get_lock(), threading.Event(), q,
                                  state_update=lambda **k: state.update(k))
    t1 = time.time()
    stop.set()
    thread.join(timeout=10)
    print("S", tid, "limit", limit, status, cond, "plan_s", round(t1 - t0))
    b, case = H._h2_case(n, cfg, state)
    f = case.inputs
    m = run_case(case, load_pack(f.tax_pack_id, as_of=f.financial_close) if f.tax_pack_id else None).metrics
    print("M", tid, {k: (round(v, 4) if abs(v) < 1000 else round(v)) for k, v in m.items()
                     if isinstance(v, (int, float)) and ("npv" in k or "lcoe" in k or "irr" in k)})
    for side, net in (("plan", n), ("site", b.network)):
        rec = RS.plan_record(net)
        print("G", tid, side, "objective", net.objective, "reached_gap", RS.reached_gap(net), "gap_eur", RS.gap_eur(net),
              "why", rec.get("plan_why"), "method", rec.get("plan_method"), "options", rec.get("options"))
    print("F", tid, [x for x in (getattr(case, "flags", None) or []) if "plan_" in str(x)], "case_s", round(time.time() - t1))
```

After the figures: put them into the PR text beside ammonia's table, tell Finance, then the second pass and Finance give their verdicts; engine gatekeeper, Security and UX are in on the code head.
