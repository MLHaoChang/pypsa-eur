# FP-OLD-1 slice B (stored-copy sites): state on branch claude/fp-old-stored-sites

Stacked on claude/fp-old-recipes (PR #2496, slice A). Code changed, NOT yet pinned or tested:
- project_summary `_latest_run` (fingerprint is now a callable taking the recorded value)
- run_envelope `_fingerprint`/`_exact`/`identity(recorded=)`, `_standing`, `chain_head` (re-match on mismatch), `_pickup`
- assistant_tasks `_fingerprint(recorded)`, `_stale`
- experiments `_public_preflight` (~l.495), `prepare_experiment` baseline evidence (~l.541; l.586 is same-process, no recipe question)
- study_chain: `NetworkProbe.match`/`matching`, `evaluate(network_match=)`, bundle_chain saved-fork probe
- supply_architecture_runner `_saved_base(base_row, recorded)`, `_stale`
- workflow_tools run_sensitivity_sweep name-conflict check (stored case spec fingerprints)

To do:
- Pins for each (pattern: tests/test_input_recipes_sites.py `stamped` + `newer_recipe`), red when reverted, alone in a fresh process.
- GK B R2: the study-chain probe must not start an extra walk on the poll path. `settled_input_fingerprint(recorded=)` now reads the same cached `(newest, digests)` entry, so a cache hit needs no walk. Consider having the probe keep that set instead of calling back. bundle_chain's lambda re-walks a saved fork on a mismatch: give it the set instead.
- Not done: results_workbook/scenarios.py:306 + routers/results.py:3359 base_basis; harness/sensitivity_comparison.py:271; harness/effects.py 141/229/301/320; harness/experiment_execution.py 191/289/420; harness/experiment_reconciliation.py 225/232; harness/experiment_comparison.py 43/120/171; harness/experiment_two_case.py:161; harness/navigation.py:434; harness/navigation_join.py:44; harness/run_shipped_engine.py:787. Some may be same-process (no recipe question); say so per site in the PR.
- ic_sensitivity.py 272 (live vs saved, both now: no recipe question) and 315 (base fingerprint stored at sweep start): after finance-2 04 merges.
- Slice B must merge before 05 (v2) does.
