# FP-OLD-1 slice B (stored-copy sites): state on branch claude/fp-old-stored-sites

Stacked on claude/fp-old-recipes (PR #2496, slice A). Code changed; pinned in tests/test_input_recipes_stored.py (stored sites) and test_input_recipes_harness.py (harness sites):
- project_summary `_latest_run` (fingerprint is now a callable taking the recorded value)
- run_envelope `_fingerprint`/`_exact`/`identity(recorded=)`, `_standing`, `chain_head` (re-match on mismatch), `_pickup`
- assistant_tasks `_fingerprint(recorded)`, `_stale`
- experiments `_public_preflight` (~l.495), `prepare_experiment` baseline evidence (~l.541; l.586 is same-process, no recipe question)
- study_chain: `NetworkProbe.match`/`matching`, `evaluate(network_match=)`, bundle_chain saved-fork probe
- supply_architecture_runner `_saved_base(base_row, recorded)`, `_stale`
- workflow_tools run_sensitivity_sweep name-conflict check (stored case spec fingerprints)

Done since (each pinned in test_input_recipes_stored.py, red when reverted, passes alone):
- run_envelope `settle` (no-receipt path keyed to `before`), `admitted_write` receipt (keyed to `expected`), `answering` (before keyed to the chain head, after to before), `_grant_setup` precheck: PR-B, pinned.
- harness/experiment_execution.py 191/289/420: matcher on the preflight's exact digest, pinned in _harness.py. The preflight's echoed plain value is not compared there.
- ic_sensitivity.py `saved_base` (live vs saved, both read now): no change. `evaluate` (base stored at sweep start): re-match through `runs.input_fingerprint(recorded=)` on a mismatch only: PR-B, pinned.
- GK B R6: `runs._read_set`'s multi-recipe path hashes through `runs.input_digest_set` (a seam). test_study_chain_routes' seven hash-hooking tests take a `recipes` param (one/two); the two-recipe variants hook that seam, assert two vouching digests, and six go red without the seam (the pin-lock one reads `input_fingerprint` on both paths).
- Mocks of `assistant_tasks._fingerprint` / `run_envelope._fingerprint` in test_durable_conversation_requirements, test_provenance_graph_pins, test_run_profile_ipp take the new `recorded=None` argument (assertions unchanged).

Still open:
- GK B R2 (one-walk pins exist in test_input_recipes_stored.py; confirm and drop): the study-chain probe must not start an extra walk on the poll path. `settled_input_fingerprint(recorded=)` now reads the same cached `(newest, digests)` entry, so a cache hit needs no walk. Consider having the probe keep that set instead of calling back. bundle_chain's lambda re-walks a saved fork on a mismatch: give it the set instead.
- Recheck (test_input_recipes_harness.py pins most of these; not re-verified here): results_workbook/scenarios.py:306 + routers/results.py:3359 base_basis; harness/sensitivity_comparison.py:271; harness/effects.py 141/229/301/320; harness/experiment_reconciliation.py 225/232; harness/experiment_comparison.py 43/120/171; harness/experiment_two_case.py:161; harness/navigation.py:434; harness/navigation_join.py:44; harness/run_shipped_engine.py:787. Some may be same-process (no recipe question); say so per site in the PR.
- Slice B must merge before 05 (v2) does.
