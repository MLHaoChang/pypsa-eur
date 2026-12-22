Work in progress for PR #3081; this folder is only on the branch claude/gridspine-coherence-01-next. Remove it before anything goes to the PR branch.

PR head 4c6381b2. SECURITY OK on it. GK A2: NOT OK, one ask (issuecomment-7946340988). App half and second pass: asked, no answer yet.

To do, in one push:
1. test_campus_run_queue.py: its stand-in network cannot be judged, so checked_solve is stubbed in the fixture (done here; 27 tests with test_campus_island_tuning pass). On the PR head five tests there and one in test_campus_island_tuning fail.
2. test_dc_curtailment.py::test_a_failed_run_keeps_no_record_of_the_last fails for both parameters: it asserts the old rule (record dropped at solve start). GK A2's ruling in issue 01 says a solve that writes nothing leaves every record. Ask GK A2 (5) to confirm before changing it; then assert that the record and its series are the last run's. Look for other tests of the old rule.
3. F1: two organizations, the check names the other one's network.nc with the matching sha256: not verified, nothing opened.
4. Body: the standalone power flow limit now also withholds the results pages. pr-body.md here is the current body.
5. Run the rest of suites.sh and every test that starts a campus or planning run: the suites found items 1 and 2, prepush did not (its steps are cut at 600 s).

Mutants (mutants-on-d0e9c788.txt, solver and gate code of d0e9c788; the run was stopped before its end). Survivors:
- Killed since by newer tests: partial_dispatch.py 173 (sub-networks), `_writes.undo = _guarded_restore` removed, the fingerprint pop.
- Probably killed since, not re-run: `self.undo()` removed, line 140 (both).
- Moot: gridspine_service.py:261 (line replaced).
- Argued equivalent: runs.py:654-655; partial_dispatch.py:64 (`n.meta` is never None); solver_service.py:1174 (`_unfreeze` is also called by the outer handler; it matters only for a raise in two lines).
- Not argued yet: partial_dispatch.py 101 and 163 (three forms), and any later ones in the file.
- year_study.py 358 and 364, gridspine_service.py 239, 585, 622: need the second pass (mut_plan2.py; edit its list, some lines are gone). Tests are named in it.
- GK A2's two: `!= "unknown"` back to `== "current"` in check_dispatch_source; `return True` in kept_run_stale.
- Never mutated: the lines changed after d0e9c788 (saved_solve.py, gridspine_service.py, routers/projects.py, kept_run_stale).
Tools: paths in them point at an old scratch folder; change S. Only two workers at a time: more made everything slow.
