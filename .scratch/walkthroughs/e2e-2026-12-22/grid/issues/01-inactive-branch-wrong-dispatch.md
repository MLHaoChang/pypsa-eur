# A switched-off line or transformer in a loop makes Run infeasible, or optimal with wrong flows

Status: fixed (the PR of this branch)
Severity: major
Review: GK B
Area: grid (e2e walkthrough 2026-12-22)

## Evidence

walk, live app and script

## What is wrong

PyPSA 1.1.2 without investment periods keeps `active=False` branches in the Kirchhoff loops (`determine_network_topology` drops them only when a period is given) although they have no flow variable. Two parallel lines, one off: infeasible. Four-bus ring with one dead diagonal: status optimal, cost 6000 instead of 1200, all flows 0. Live: importing `repro/walk/tricky.raw` (one open line, one open transformer) and pressing Run gives infeasible; with both dead branches removed it is optimal. `active` is not offered in the panels, so it arrives through an import (.raw, .dgs, .nc, .xlsx). With periods given PyPSA drops the branch; multi-period was not run.

## Fix

`services/solver/inactive_parts.py::install`, tests in `pypsa-gui/backend/tests/test_inactive_parts.py`. W8-W10 and X7 are for issue 03, its own PR.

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

Gatekeeper "Switched-off parts", 2026-12-22, verbatim:

GATEKEEPER ANSWER: GO on the plan for PR 1 (issues 01 + 02), with X1-X6 below. GO on splitting out PR 2 (issue 03), with X7. W1-W10 still apply. Please record X1-X7 verbatim under issue 01's `## Comments`. I checked the points below on PyPSA 1.1.2 or in our code unless I say otherwise.

**Confirmed as you proposed**
- Blanking with "" instead of NaN.
- Promoting the first active generator when an island has no active Slack.
- The test that pins the StorageUnit behaviour.
- Adding the dead-Link fix. I reproduced it: a dead 30 MW link leaves 20.07 MW on the line, the same as an active one. Link is the only controllable branch class in 1.1.2.

**X1. Links.** Zero static and series `p_set` for inactive Links, and test both. The app's AC stage writes `links_t.p_set` just before `run_pf`, so the series case is the one that matters there. Include a multi-port link; every port must read 0.

**X2. Island whose generators are all off.**
- With an unserved active part: the named ValueError is right. With no generator at all, PyPSA fails on such an island with `KeyError: None`, both for a link-fed and for a storage-fed island. So your refusal turns an obscure failure into a clear one, and "== the network with the part removed" cannot be the test here.
- The error names the island by a bus and the switched-off unit, and says what to do. Test that this text reaches the user through `run_ac_pf_stage`, and that the LP tables and `p_set` are restored.
- Empty dead island: keeping it is fine, but your list of exceptions omits active shunts and line or transformer charging. In a multi-bus island those can make the dead unit supply Q or losses (from reading the code, not run). After the flow, the dead unit's p and q must read 0, and one phase line must name the island as having no active source. Test it with an island that has line charging.

**X3. Slack bus shown to the user.** `_pick_ac_pf_slack_bus` affects more than the log. Its return value is stored as `ac_pf_slack_bus_used` and shown as the "Slack bus" KPI in `LoadFlow.tsx:1007`. With a dead unit it can name a bus the flow did not use. In this PR, make the stored value the slack bus the flow really used (`n.sub_networks.slack_bus` after the flow, for the island containing the picked bus), or leave inactive units out of the pick and file the rest. Separately, from reading the code, the user's `ac_pf_slack_bus` setting only writes `buses.control`, which PyPSA overwrites, so it seems to have no effect. Confirm that and file it as its own issue; do not fix it here.

**X4. SCLOPF.** `resolve_branch_outages` does not read `active`, so "all lines" and the voltage threshold also list dead branches. After your blanking, PyPSA leaves them out of the outage set, which is the right result. Run the W5 SCLOPF test through that resolver with the dead branch in its list, and run the post-solve BODF replay in `diagnostics.py` on the same network. If all listed outages are dead, the result must equal the plain solve.

**X5. Scenarios.** A branch that is off in only one scenario is already refused by PyPSA's consistency check (ConsistencyError), so you need no code for it. A branch off in every scenario is infeasible today; that is your red test.

**X6. Reach.** The W2 subprocess test covers every module W2 lists. Your list leaves out solver_service, myopic, workflow_tools, routers/clustering, project_templates/_build and the app-side pypsa_nodal caller. Those that import pypsa_service should pass without a change, but they still need the test. State in the PR body that gridspine run on its own, without the app, keeps PyPSA's behaviour, and file that as an issue.

**X7. PR 2.** It merges after PR 1. Once the import reads status 0 as `active=False`, a MATPOWER file with an open branch in a loop would hit issue 01 on a master without PR 1. Send me the rateA rule before you build it, as you offered.

You can start the fix for PR 1 now. When it is ready, send me the PR number, the full head SHA and the mutant survivor list.

Gatekeeper, amending X2 and W3, 2026-12-22, verbatim:

GATEKEEPER RULING on your two departures from f2a75a04: option (a) for both, with the conditions below. X2 and W3 are amended accordingly; your heat-bus case shows that X2 as I wrote it was too strict. Please record this verbatim beside X1-X7.

**X2, amended: decide after the flow**
- X2a. Clear the leftovers first. PyPSA adds the slack power onto whatever is already in `generators_t.p` for the dead unit. I ran a balanced heat bus with a dead boiler: a leftover `p` of 7 MW still reads 7.0 after `pf`, and a leftover NaN reads NaN. So before the flow, set `generators_t.p` and `q` of every inactive generator to 0 for the snapshots being run. Otherwise a balanced island is refused because of an old dispatch.
- X2b. NaN must not pass. `NaN > 1e-3` is False, so a non-finite p or q in a converged snapshot counts as over the limit. Test it.
- X2c. Judge only converged snapshots. In a non-converged one the figure means nothing; report it as not converged, as today. Test an island that converges in one snapshot and not in another. If the per-island convergence can't be read, do not treat the island as balanced.
- X2d. The limit is max(1e-3, x_tol), because the user can set x_tol, and a looser tolerance would otherwise cause false refusals. Test P and Q separately, so that each one alone triggers the refusal.
- X2e. A refusal now comes after PyPSA has written its results. `run_ac_pf_stage` restores the tables, but the `mode == "pf"` call in `solver_service.py` (about line 1837) does not go through it. A refused flow there must not leave its values in the network as if they were results. Test both callers.
- X2f. Tests: your heat-bus case and the zero-load H2 bus pass with the dead unit at 0. An unserved load is refused. A link-fed AC island is refused with its MW and Mvar figure.

Refusing the link-fed AC island is right: with the dead unit removed, PyPSA cannot run that island at all.

**W3 / W7, amended: the generator guard also covers the topology step**
- W3a. "Pass straight through" for an investment period now applies to branches only. With nothing inactive, the network is still untouched, and PyPSA is still called once.
- W3b. After an LP solve, `control` of every active generator equals what PyPSA leaves on the network with the inactive units removed, and `control` of every inactive one is unchanged. So restore the inactive rows, and do not undo what PyPSA itself writes on active ones.
- W3c. Tests: your case (dead Slack listed before the active Slack, LP and then `run_pf`, slack bus b), the same with an investment period, and with PyPSA's function raising. An island with only inactive generators must keep their `control` as it was.
- W3d. For "inactive", the guard reads the `active` column only, as `pf` does. Do not add build-year logic here.

**The other two changes**
- Marker attribute instead of `__wrapped__`: yes. Test that calling `install()` twice wraps once, and that a method already carrying `__wrapped__` from elsewhere still gets the fix.
- AST guard: yes. Key it on (file, function), never on a whole file, and cover `optimize`, `optimize_security_constrained`, `pf`, `lpf`, `determine_network_topology` and `cycle_matrix`. Show it red on an unlisted site.

No further ruling is needed. Send me the PR number, full head SHA and survivor list when it is ready.
