<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# DC 72 hand-off (builder session_01G7qCuk431yXd9ijvHMwfLt, context limit)

Split agreed by GK A (55) and GK B (98): PR 1a backend (this branch, `claude/dc72-ram-groups`) → PR 1b disclosures → PR 1c editor (branch `claude/dc72-cc-editor`, holds the frontend at commit before "the editor moves to its own PR"; rebase onto master after 1a/1b). Merge 1a → 1b back to back. PR 2 = maintenance windows, same shape, same amendments. All verdicts are in issue 72 `## Comments` except GK A (55)'s second message below (record it there).

## 1a state (no PR yet; not pushed through prepush)
Built: `services/adequacy/ram_inputs.py` (store, typed `RamInputError(kind, msg)`, `replace_unreadable`, identical save is a no-op, caps, `apply_to_fleet` with missing-member refusal and "k of g groups modelled"), `CommonCauseError(kind, message)` in common_cause.py (+ `_TYPED_REFUSAL_CALLS` in test_tool_error_kind_manifest.py), GET/PUT `/api/results/fmeca/common_cause` (routers/results.py, `unknown_members`, ctx_read 409 network_busy), FMECA reads groups (payload byte-identical to master without groups, literal pinned), MC runner (`_common_cause`, `_diagram_names`, `_with_common_cause` goal block, record `ram_inputs_basis` + `common_cause_not_in_fleet`), `study_state.edited_since` checks `ram_inputs_basis`, elcc.baseline_key hashes events only when present (literal pinned), workbook `_fmeca` reads the run's groups and names a refusal, project_contents entry (_ALL) + lock file in NOT_CARRIED, write-rules row, not_via_chat fragment (`unbuilt` until 1c), tool-error-kinds fragment, xlsx header "Criticality €/yr", release note. Tests: tests/test_adequacy_ram_inputs.py (all pass at last run).

## Left for 1a (GK A (55) Q2 conditions, GK B (98))
1. Q2-1: an MC record WITHOUT `ram_inputs_basis` reads stale when the groups file exists, unchanged when not (only MC records: find how to tell an MC record in `study_state.edited_since`, e.g. add a marker key in mc_loop_runner's record). Test both.
2. Q2-2: a groups file that exists but cannot be read reads stale whatever the record holds (`inputs_changed` OSError → True; a parse-failing file already differs by digest). Test.
3. Q2-3: a mutant skipping the MC check is killed (existing tests should; confirm in the mutant run).
4. Q2-4: whole-dict pin that an EH/front/sweep/margin record's `study_basis` is unchanged before/after a groups edit.
5. GK B: an explicit viewer-403 test on the PUT; the test file docstring says why there is no other-org test (the route acts on the active project); the foreign lock is pinned as 409 `project_locked` (done).
6. 1a's PUT refuses with a named kind until 1b lands (GK A (55)): e.g. a `WRITES_OPEN = False` gate in the PUT, which 1b flips; tests set it via a fixture. Literal kind in the HTTPException dict + fragment entry.
7. prepush (`scripts/coord/prepush.sh`), mutants (background subagent, <580 s per batch) on ram_inputs.py, the changed common_cause branches, the basis gate and baseline_key; mp-code-review against issue 72; PR body: the FMEA sweep does not consume groups (why it gets no basis), the pair group RAISES the template's availability (the beta model as built), survivors.

## 1b (GK A)
"common-cause groups stored, not modelled here" when groups are stored, with a test each: /copt (copt_endpoint.build_copt_payload "assumptions"; route needs storage_dir), the EH adequacy stage (eh_stages.freeze_fixed_plan note sinks ~1194/1231; callers front.py:618/622, eh_study.py:393; eh_study.py is in issue 28's area: clear with the coordinator first), the chain RAM stage (study_chain/bundle_chain.py `_run_ram` ~183, assumptions/basis_note). Flip the 1a write gate.

## 1c (UX + GK B)
The `claude/dc72-cc-editor` branch: CommonCauseSection.tsx + tests; FmecaSection/RbdSection name `cc_*` refusals; UX (50)'s nits ("Any one must be up", text font for "Not established"). Update to 1a's API: `putCommonCause(expected_version, groups, replace_unreadable)` (already there), show `unknown_members`; the not_via_chat entry goes to `manual`. Shots via scripts/coord/shots.sh.
