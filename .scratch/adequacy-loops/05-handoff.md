<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Issue 05, Links built in steps: conditions and state

The issue file itself arrives with #3084; move the conditions there under `## Comments` once it has merged, and close it.

## Conditions of the plan GO (GK A2 (3), taken over by GK A2 (4)), verbatim

C1. Merge after #3080. It adds a `cls` argument to `ActivityContext` and `vintage_breakdown` and already counts Link steps in the reliability diagram through `period_capacities`. After the merge there is one rule for Links: test that the diagram's Link capacity and `ActivityContext(n, "links", ...)` agree in every period, and update the `cls` docstring.
C2. Link sweep (issue 15). That branch asks whether the parent row is active, so a retired parent with later steps in service reads "not active in any period" and is not swept. Whichever of you merges second uses the largest value of `capacity_by_period` there, with that case as a test. I am telling that session too.
C3. Business-case report: stamp the rule on the stored report. In `runner.staleness` an unstamped report reads stale with its own reason when a Link whose capacity it prices has steps that change its capacity in some period. Test with a report written by master.
C4. Campaign log entries go through `edited_since` too. `record_entry` must copy the stamp; without it, a new entry on an affected network reads out of date at once. An old entry on such a network reads True. Test both.
C5. The portfolio block has its own fingerprint (`portfolio.py`), and it does not move when only the rule changes. Add a marker to the hash only when a Link has steps, as `_derived_store_roles` does, so every other network keeps master's fingerprint. Test both sides.
C6. One shared place for the stamps, with the link sweep's `class_b_rule`: one helper in `edited_since`, not two parallel checks. A test lists every runner that writes a study record and fails when one lacks the stamp.
C7. Old-record tests use records written by master, not hand-made ones (GK A (71) 13).
C8. Further cases: steps from the myopic strategy (`source: "myopic_freeze"`), an import link with steps and an energization schedule (the lower of the two applies in each period), a step that retires inside the horizon, and a breakdown that does not add up to `p_nom_opt` (plain rule, as today).
C9. List every remaining `solved_capacity` read of a Link that feeds a per-period figure, each fixed, filed or not affected with its reason: `run_gates.py:786,795` (your 7b), `mc_loop_runner.py:590`, `storage_inventory.py:105,124`. For 7b, say in the issue which way it errs.
C10. A network without Link steps keeps every number and payload byte for byte; pin it with a whole-dict literal from master.

Also from the GK: the PR body claims "split equals StorageUnit" only for a Store whose steps follow its Links; second pass needed, Security not; UX only if a new reason text reaches the screen (it does, see below); the release note says which figures change and that affected studies ask to be run again.

## State

Done with tests: C3, C4, C5, C7, C8, C10, the stamps half of C6 (`private_study.RULE_STAMPS`, `study_state._ENGINE_RULES`), and `eh_report.report_freshness`. Issues 06 and 07 are filed.

C9, for the PR body:
- `run_gates.py:786,795`: filed, issue 07.
- `mc_loop_runner.py:590`: not affected, it reads Generators only.
- `storage_inventory.py:105`: not affected, a StorageUnit.
- `storage_inventory.py:124`: a split battery's final size. The Monte Carlo reads its power per period beside it and uses it only as the energy ratio's denominator. `site_peak` and `dc_energization_timeline` count only batteries that no solve sizes, which have no steps. `compare/dispatch.py` keeps the final energy in every period: filed in issue 06. `compare/storage_cycling.py` reads the Store's steps.
- `rbd.py`: #3080 fixes it (C1).
- `commercial/billing.py:210` and `results/curtailment.py:226`: not affected. The commercial layer refuses size bounds per period on the connection, group and export Links (`lp_bindings.py`, "per-period vintage bounds"), and a connection fee refuses a myopic solve. A myopic solve without that fee still bills the final size: not fixed here.

Templates: all 9 built by their builders; 0 of 32 Links change capacity in any period, none has steps. Unsolved builds, so this shows no shipped steps, not solved verdicts.

Open:
1. Done: Compare and the figure trace have their tests. The spec review then found, and this branch fixes with tests: the harness copied loop and Energy Hub records without the stamp, so no engine loop would have been applied; and an old study whose own copy built steps the project's network does not hold read current (now "cannot tell": `activity.link_steps_unread`).
2. C1 after #3080 and C2/C6 with `claude/link-sweep-solved-size` (issue 15, #3092). It expects to merge first and has the public `class_b_rule_moved(record, *, network, ctx, other_project)`; its row joins `_ENGINE_RULES` and its stamp `RULE_STAMPS`. `engine_rules_moved` takes the solver settings too. #3092 names a cause for "out of date": this rule needs its own, or the screens say the network was edited.
3. Done on a47f8ed4: affected tests (all files pass; most ran on 6ec3b9d1, before the last small fixes), mutants (below), mp-code-review. `prepush.sh` failed only on formatting, fixed since. Repeat the affected tests and `prepush.sh` after merging master, then open the PR.
4. UX words agreed with UX (68): "an app update corrected how capacity built in steps is counted" on the card (out of date, unconfirmed) and in the workbook. Issue 08 filed: the workbook says "Out of date" where the card says "Unconfirmed".

Mutants (`mutants.py` against `test_vintaged_links.py`; `eh_report.py` against `test_eh_report_input_stamp.py`, the workbook against `test_business_case_routes.py`): two survive on the changed lines. `compare.py`, `meta.get("network_revision") or 0`, is master's own code. In `link_steps_move`, dropping `str(name) not in entries` only costs time (a Link without an entry reads the plain rule).
`tests/fixtures/vintaged_links_master.json` was written by master 3ec1ec89 through the real routes, on `tests/vintaged_link_fixtures.py`; only the EH study's engine was replaced by a stub (`fake_done`), and its project folder and sidecar digests were cleared.

Existing tests edited, both because the fake project has no network, so its hand-made record needs the stamp: `test_adequacy_ram_inputs.py` and the ledger-row test in `test_harness_engine_loops.py`. Name both in the PR.
