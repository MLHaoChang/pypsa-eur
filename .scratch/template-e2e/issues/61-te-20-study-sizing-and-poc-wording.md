<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Study sizing from the request, and the PoC grid wording

Status: done
Model: claude-opus-5-5
Review: GK A
Blocked by: te 51 import-capacity-ignores-p-max-pu (related)
Size: M
Type: task
Source: te 20 hand-off (#2138, #2139); issue 20 file is owned by a live session (filed 2026-11-28 from the coordinator's follow-up lists)

## What is left

- (a) `eh_study.py` should pass the study request to `sizing_summary_from_network`, and the off-grid check wording needs a pass (te 09+12 area).
- A PoC grid generator without an import Link reads "unbounded" while section 5 lists it as a site asset (risk named in #2138). Unfiled until now.
- Related: te 51 (`import_capacity` ignores `p_max_pu`) is already filed as needs-triage.

## Comments

### GK A (54) plan GO, with conditions (2026-12-13, verbatim)

(a)
1. The study entry point is the wrapper `run_eh_study` (eh_study.py:~1706), and its only production caller is eh_study_runner.py:~660. Thread `request` through the wrapper as well. The ~30 tests that call `S.run_eh_study` directly keep request=None and today's output.
2. Declare and test the behaviour change on carrier-picked networks. With a request set, `import_capacity` no longer returns NO_REQUEST_REFUSAL (eh_report.py:~152): it reads a limit and within/exceeds. Add a test that the same network reads the refusal with request=None and a limit with the request.
3. Add a strong_grid byte-identity test on an eh_role- or eh_poc-marked network (sizing summary unchanged with and without the request), pinned against a literal or master's output, not the same code with request monkeypatched to None (GK A (32) W1).
4. Pass only what `_pack_for` reads (`archetype`, `pack_overrides`), or say why the full model_dump is needed. The request never enters the record, `_assumptions_hash`, the freshness basis or any fingerprint.
5. In the PR body, say what you checked on the off-grid wording claim. The report sets "off_grid" only from `cap.off_grid`, which needs the off_grid pack's p_max_pu=0 on the private copy (archetypes.py:~328). Your red test must show it reached through the real runner path.

(b)
6. `untied_poc_buses(n)` reproduces the report's current rule exactly: the same `bus\d+` ports list and the `not n.links.empty` guard. It ignores Lines/Transformers, p_nom, `active` and per-period activity, and does not narrow to the selector's bus0/bus1. The report's `touching` test calls it, so there is one rule. Parity tests include a PoC touched only by a multi-port Link's bus2 (stays touched) and a Line-only PoC (stays unbounded, as today).
7. The slack/product filter (`_is_slack` + process_role in {buy_in, shortfall}) lives in one place, both readers call it, and neither keeps a copy. Don't reuse `process_products.is_helper_generator` (different rule). Putting the helper in flow_service and having eh_report import it avoids the lazy import. Either way is fine, but no cycle.
8. Extend test_grid_bus_one_rule.py with the untied-PoC case: the report's supply set equals what `_site_assets` leaves out, and a slack on that bus stays a section-5 asset.
9. Declare and test the case where the only generator is an untied PoC one: asset_count goes to 0 and `presence_assets` raises (flow_service.py:~1484). Assert the outcome you intend.

General
10. Kill mutants on every changed guard: the port regex, the links-empty guard, each part of the slack filter, request threading (drop it → red), and the revert mutant for each change (GK A (52) T1). List the survivors in the body.
11. Add a release note under doc/release-notes.d/.
