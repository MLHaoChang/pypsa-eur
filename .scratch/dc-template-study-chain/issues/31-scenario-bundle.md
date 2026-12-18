<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 31 Scenario bundle

Status: done
Model: claude-opus-5-5
Model tier: opus
Review: GK A + GK B
Blocked by: 01, 11
Size: L
Wave: W4
Source: DC study-chain plan (owner task 2026-12-03), spec `.scratch/dc-template-study-chain/spec.md`; owner decision DC-CHAIN-D7
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only; no client, consultant or OEM names, scope text or client figures.

## What

Section 2.3. It creates three forks from the stress bundle (or user-named ones), runs the chain per fork as a durable task, and compares them. Ledger edits on the base propagate, and fork overrides are kept.

## Acceptance

- An edit on the base marks all three out of date
- Per-fork overrides survive
- The comparison table reads the forks' own records

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/`, `pypsa-gui/frontend/` or `.scratch/`.

`services/study/forks.py`, `option_ranking.py`, `services/study_chain/bundle.py`

## Surfaces

- Guided: "Three futures" step inside step 5 or 6 (one entry point)
- Expert: The bundle manager

Each PR states the before/after template results when it changes them (MONEY-YR-SEED-1 pattern).

## Comments

- 2026-12-03, PR A (backend) plan GO from GK A (44), conditions verbatim:
  - Q1: pin with `_network_input_fingerprint`, as you propose, but on the fork's network as saved and loaded, before any override is applied (C3). Q2: keep the planning runner in PR A.
  - C1. Study forks are untouched: `owner_base_project` forks still refuse the parent-marker path, and the existing fork tests stay byte-identical. A bundle fork resolves the template ledger through its parent only by `owner_bundle_base`, never by name. Test both directions.
  - C2. Overrides fail closed by name: the key allowlist (`stress_member`, `load_growth`, `fuel_price`, `availability_target`), finite values, stated ranges as literals, and a member that exists in the base's bundle. An unknown key is refused, never ignored (GK A (33)). Problems are joined into one named list.
  - C3. Fingerprints: overrides are applied at run time only, so the planning pin is the fingerprint of the saved fork network before overrides, and the overrides are covered by the effective-ledger pin. Test: after a run, opening the fork reads fresh, not out_of_date. Then change one override: only that fork goes out_of_date. `availability_target` (no LP effect) never enters `_network_input_fingerprint` (GK A (41)). Without a bundle, both DC templates' `_network_input_fingerprint` and IC digest are unchanged, pinned as literals.
  - C4. Override application reuses the owners' code, never a copy: the stress member's event comes from stress_bundle's own member and event function, called not re-implemented, with a test that it equals stress_bundle's figures. Load growth scales `loads_t.p_set` and static `p_set` alike. The fuel price scales only the fuel part of the cost: name exactly which components and attributes are scaled (Generator and Link `marginal_cost`, static and time-varying, and the gas or diesel supply path the CCGT and gensets draw from), chosen by carrier attributes, not names. Test the CCGT and genset paths with literals. Anything the scaling cannot reach (e.g. a fuel cost folded into a non-fuel carrier) is listed in the run notes as not scaled.
  - C5. The durable task runs each fork's solve through the same solve path and guards as a plain solve (GK A (43) ruling 2), on the fork's saved project, never touching the base's resident state. Cancel and fail settle the run and mark the attempt failed. A step that fails leaves the other forks' records intact. Test cancel mid-chain and a failing fork.
  - C6. The comparison reads each fork's own planning record only. A fork whose record is missing or out_of_date is not ranked as current: it is listed with its reason, and the ranking says how many were judged. Test a stale fork. `lowest_lifecycle_cost` uses the existing tie rules and too-few refusal, and the existing variants stay byte-identical (test_option_ranking unchanged).
  - C7. Stages with no runner read not_run with "no runner yet", never as passed. The registry is the only place a stage is run.
  - C8. Lifecycle: create_bundle under the project lock, returning 409 when one exists, with exactly 3 distinct members. Deleting the base while bundle forks exist is refused by name (or cascades explicitly; say which, and test it). Deleting a fork removes it from the base's `scenario_bundle` index.
  - C9. Routes: GET reads through `ctx_read` or the established read helper (no mutation lock); the POSTs take the write lock. At the trial merge I run test_route_chat_disposition, test_project_route_acl_policy, test_write_surface_lock_policy, test_golden_coverage, the inventory and route-parity --checks, and test_packaging_requirements if imports change. Run them yourself before you ask.
  - C10. Before the OK: mp-code-review against issue 31, and scripts/coord/mutants.py on bundle.py, the forks.py additions and option_ranking.py, with survivors argued. Required kills: override replaces (not appends to) the base row, the parent-resolution owner key, the stale-fork exclusion, the fuel-carrier selection, the load-growth factor, and the chain's next-on-terminal step.
  - Tests pin literals, never the module's own constants.
- 2026-12-03, GK A (44) answer to the C6/C7 clash: option A accepted; C7 amended, verbatim:
  - C7′. The bundle task records a no-runner stage that is upstream of a runner stage as `skipped`, reason "no runner yet", via record_stage. It never records not_run as passed, and never records `skipped` for a stage that has a runner. Downstream no-runner stages stay not_run. The skipped record pins its own upstream, so a base ledger edit still cascades to planning (test it). The comparison and Guided name the skipped stages per fork ("judged on planning with load, time base and RAM not run"). When a runner is registered for a stage, the next bundle run runs it instead of skipping it: test with a stub runner registered in the test.
- 2026-12-03, GK B (82) conditions for the durable task and app slice of PR A:
  1. No orphaned run (RUN-NEVER-ORPHANED-1): a bundle shown as running always has a live queued or running job. Each of these settles the run with a named reason, tested: cancel mid-chain, a step failure, an enqueue failure for the next step, a server restart mid-chain (resume or settle `interrupted`), deletion of a fork or the base while running.
  2. Atomic create under one `project_meta.locked` section: two concurrent creates give one 201 and one 409, no half-written index. POST run while a run is active gives 409.
  3. Bounds on every write path (OFFERED-FIELD-BOUNDS-1); an override re-sent unchanged is no change (no restale, no new run).
  4. Unreadable is not absent (MARKER-UNREADABLE-1): an unreadable or invalid `scenario_bundle` index or `scenario_overrides` reads as a named problem, never "no bundle".
  5. Fork ACL comes from the base; a non-member gets the same refusal for a fork id as for the base, unknown and no-access alike. Forks don't appear in project lists as ordinary projects; state what they show as.
  6. PIN-FRESH-1 for `record_stage` on a fork's saved project; GET never takes `mutation_lock` blocking (READ-EPOCH-1).
  7. Fragments: chat disposition, write-surface lock policy, not-via-chat, passing `tests/test_not_via_chat.py`.
  Mutants on the new queue kind and the router in the PR body.
- 2026-12-03, PR B entry point agreed with DC 35: option C. After #2340 merges, PR B adds one sentence to `harness/workflows/sources/dc-study-chain.md` `## Step: operate` and regenerates with `tools/generate_workflows.py`.
- 2026-12-03: UX reviewer for PR B is now UX (40) session_01G7qCujXWiJZHRFQaxu5MoJ (UX 39 archived).
- 2026-12-04, PR B (surfaces) plan GO from GK B (83): Q3 A (`override_bounds` is bundle.BOUNDS itself, pinned to BOUNDS and to literals; the UI's min/max is a hint). Q4: the run union is queued, running, done, done_with_failures, failed, interrupted and aborted (no cancelled), steps add stopped, with a parity test.
- 2026-12-04, PR B plan GO from UX (41): Q1 A (Improve card line "Three futures >"), Q2 A (a Scenarios tree node with a detail pane, no new SlidePanel). Conditions 1-12: no raw codes, the failure banner names futures, labelled override fields, a visible Run reason, the shared confirm for Delete, money in mono, a one-sentence skipped-stage line, the out-of-date sentence, a compact Guided view, a two-sentence harness pointer, picker hiding, and shots.
