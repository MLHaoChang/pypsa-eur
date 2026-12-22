# A switched-off line or transformer in a loop makes Run infeasible, or optimal with wrong flows

Status: ready-for-agent
Severity: major
Review: GK B
Area: grid (e2e walkthrough 2026-12-22)

## Evidence

walk, live app and script

## What is wrong

PyPSA 1.1.2 without investment periods keeps `active=False` branches in the Kirchhoff loops (`determine_network_topology` drops them only when a period is given) although they have no flow variable. Two parallel lines, one off: infeasible. Four-bus ring with one dead diagonal: status optimal, cost 6000 instead of 1200, all flows 0. Live: importing `repro/walk/tricky.raw` (one open line, one open transformer) and pressing Run gives infeasible; with both dead branches removed it is optimal. `active` is not offered in the panels, so it arrives through an import (.raw, .dgs, .nc, .xlsx). With periods given PyPSA drops the branch; multi-period was not run.

## Fix

Planned for this PR. Red tests: `pypsa-gui/backend/tests/test_inactive_parts.py`; `services/solver/inactive_parts.py` is a stub. GK B: GO, class level, with W1-W10 (below; W7 is issue 02, W8-W10 issue 03).

## Comments

GK B (113), 2026-12-22, verbatim:

WALK-FIX-1 plan GO, option (a) class level, with W1–W10. I reproduced finding 1 on PyPSA 1.1.2: a 4-bus ring with a dead diagonal gives 6000 and zero flows, against 1200 without it. Please record these conditions in your issue file.

**Finding 1, the topology wrapper**
- W1. Do NOT install it in `services/__init__.py`. The live-parse sandbox child runs `from services.library.live_parse import main` under rlimits with sockets blocked, so PyPSA must never load there. Put an idempotent `install()` in `services/solver/inactive_parts.py`. Call it from `services/pypsa_service.py`, and from any module that calls `n.optimize` or `n.pf` without importing that one. Run `test_live_parse_sandbox`.
- W2. Prove the reach in subprocesses, because pytest's own imports hide a gap. For each module with a solve call site, import only that module in a fresh interpreter and assert that the wrapper is installed. The sites: solver_service, solver/myopic, operational, operational_gap, island, process_uc, adequacy/island_survival, sizing_loop_runner, sweep, workflow_tools, validation_service, routers/clustering, project_templates/_build, and the service that drives gridspine/producers/pypsa_nodal.
- W3. With no inactive passive branch, PyPSA's own result is returned untouched (one call, no second find_cycles). With `investment_period` given, pass straight through.
- W4. PyPSA's adjacency already leaves inactive branches out when it maps buses to sub-networks, so keep that map and change only the branch's `sub_network`, cycles and bus controls. Keep the call's arguments (`skip_isolated_buses`) and return value.
- W5. Tests, each `==` the network with the branch removed (cost and flows): parallel lines, ring diagonal, a dead transformer in a loop, a dead bridge between two islands, SCLOPF, rolling horizon, and a scenario (stochastic) network, or an explicit pass-through for it. Assert flows as well as cost.
- W6. A canary test shows that unwrapped PyPSA still has the bug, so a PyPSA upgrade that fixes it tells us to delete the wrapper.

**Finding 2, `run_pf`**
- W7. Cover StorageUnits as well as Generators for `control`; check how `find_bus_controls` and the slack choice treat both. An inactive Slack unit must not be chosen as slack. Restore in `finally`, only the rows you changed, and test it with `pf` raising. The seeded `lpf()` runs inside the same guard. An inactive shunt's own p and q read 0. An island with no active unit keeps today's behaviour or gives a named refusal, never a silent slack.

**Finding 3, MATPOWER**
- W8. rateA = 0 means unlimited, and PyPSA has no such value. Pick one finite rule, apply it in one place, and tell the user in the import summary how many branches it covers. The export writes those back as 0 only if they can still be told apart; otherwise it writes the number. Never write inf into the network.
- W9. Pg goes to static `p_set` and never changes the LP dispatch. PyPSA fixes dispatch from `p_set` once any series `p_set` exists, so test the LP both with and without a series `p_set` on another unit. A pf comparison on case14 also needs the bus type (slack, PV), Vg, Gs/Bs (MW and MVAr at 1 pu), ratio (0 = 1, tap on the from side) and the shift sign. Hand-check one asymmetric tap and one shift against your Ybus solve, not only the round trip: an import and export with the same sign error round-trip cleanly.
- W10. Export: transformers use their own s_nom base for x and r, converted to baseMVA; status comes from `active` for branches and units. Anything the format cannot carry (Links, StorageUnits, series values) is named in the export's comment header or change-log line, not dropped silently.

Size: if the three together pass about 1,500 changed lines, split MATPOWER into its own PR. Run `scripts/coord/mutants.py` on inactive_parts and pf_seed, and list the survivors in the PR body.
