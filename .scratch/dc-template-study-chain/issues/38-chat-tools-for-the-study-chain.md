<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 38 Chat tools for the study chain

Status: done; reads in #2658 (PR A), study-basis writes in PR B; run tools moved to 38c
Model: claude-opus-5-5
Model tier: opus
Review: GK B
Blocked by: 01, 35
Size: M
Wave: W4
Source: DC study-chain plan (owner task 2026-12-03), spec `.scratch/dc-template-study-chain/spec.md`
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only; no client, consultant or OEM names, scope text or client figures.

## What

Read tools for the stage records, data gaps, BESS requirements, RBD and FMECA, and mix comparison; run tools per stage behind confirmation cards; capability inventory regenerated.

The data-gap reader serves `GET /api/projects/{name}/study-chain/assumptions` (issue 05); its typed tool lands here.

The study basis's writes (issue 40b) serve `PUT /api/projects/{name}/study-chain/basis/criteria/{cid}` (a per-criterion override with why), `DELETE /api/projects/{name}/study-chain/basis/criteria/{cid}` (back to the template default) and `PUT /api/projects/{name}/study-chain/basis/boundary` (the system boundary); their typed write tools, behind confirmation cards, land here.

## Acceptance

- Harness tool tests
- Refusal texts name real actions (#951)

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/`, `pypsa-gui/frontend/` or `.scratch/`.

`harness/catalogue.py`, `services/chat_tools*`

## Surfaces

- As described under What.

Each PR states the before/after template results when it changes them (MONEY-YR-SEED-1 pattern).

## Comments

2026-12-12, plan GO from GK B (95), recorded verbatim. PR B may open alongside A (separate fragments).

Rulings:
- (a) Agreed: no run tools in 38. File 38c, "per-stage run tools once a stage-run route exists".
- (b) Agreed: add the "adds its typed read tool" acceptance line to issues 19 and 21.
- (c) Agreed: RBD reaches chat through tools 1 and 3.
- Gap: the plan does not mention GET/POST study-chain/data-request (`study_chain_data_request`). Keep it not_via_chat in 38, state why in PR A's body, and file it if it should get tools later.

PR A (reads)
- A1. Each tool calls the existing route function (`routers/study_chain.py` GETs, `results.py` /fmeca) and does not copy its steps. A byte-equal canonical-JSON parity test runs tool vs route on the same fixture, and a test drives the real dispatcher via `dispatch_tool_call`, not a mirror (GK B (71) #2029, GK B (93) #2608). Project access goes through the same `ProjectAccessDep` check. Include a test that kills its removal: no-access user refused, and a viewer allowed to read.
- A2. `stage`: the schema offers an enum built from the chain's own stage list, pinned `==` and in order to its source. An unknown stage is refused with a typed kind, not an empty result.
- A3. `get_fmeca` top N: min/max in the offered schema (SCHEMA-BOUNDS-1). The result is size-capped, carries the true row and SPOF totals, and names the truncation. The xlsx is a link and never bytes. Component and failure-mode names are data fields, not instructions. Include a test with instruction-like text in a name: the output is unchanged in structure.
- A4. Assumptions 409: the tool result carries `error_kind: network_busy` (ERROR-KIND-KEY-1), tested through `dispatch_tool_call` with the real write epoch held (no monkeypatched route). It reuses the existing kind. Any new kind goes in your own `tool-error-kinds.d` fragment, with a status pin.
- A5. not_a_dc_project / project_not_found: reuse the gate's kinds. Include one killing test each through the dispatcher.
- A6. effect_map classifies all three as read. The probe test binds to `inspect.signature(DISPATCHERS[tool])`. Include a test that no tool reaches a write.
- A7. Removing the parity, held-by-spec and not_via_chat entries: run test_not_via_chat, test_route_chat_disposition, test_golden_coverage, test_tool_error_kind_manifest, and `smoke/assistant_inventory.py`, `assistant_route_parity.py` and `assistant_control_matrix.py --check` at the trial merge. Setting 16a done edits only its issue file.
- A8. Mutants: one per guard (stage check, N bounds, cap/total, access dependency, each refusal mapping) and each dispatcher call site. List the survivors in the body.

PR B (writes)
- B1. Dispatchers call `put_basis_criterion`, `delete_basis_criterion` and `put_basis_boundary` (the route functions), so `_basis_write`'s gates apply unchanged. Include chat-path tests: a viewer is refused, a foreign or harness lock is refused, and `require_writable` runs on the project named (FAIL-CLOSED-GATE-1, HARNESS-GATE-ON-PROJECT-WRITES-1).
- B2. Tier write, in `confirm.ALWAYS_CARD_TOOLS`, carded (CLASSIFY-EVERY-WRITE-TOOL-1). Each guard test first succeeds unguarded, so the refusal is shown.
- B3. The card shows every bound value: cid (and its label, which may stand in for the id only where labels are unique), new value, previous value, note, and for the boundary each field. Apply binds the preview's digest, including the stored basis it previewed against. A change between preview and apply is refused with a typed 409 (GK B4 #1938). Test it.
- B4. Readback `completed` needs the stored basis, re-read from the store (not the handler result), to match the requested cid, value and note, or the boundary, and to be new against the pre-call store. Reset reads back the template default. Include a test where an earlier identical value plus no write reads not completed (RESULT-KEY-NOT-EVIDENCE-1, GK B (93) #2613).
- B5. Any value range or shape `CriterionOverride`/`BoundaryBody` enforce is in the offered schema. Route 422s reach chat with an `error_kind`.
- B6. Refusal texts: settings-held criterion → "set it in the reliability goal / finance settings"; unknown cid → the valid ids, derived from the source list (equality pin, no literal list); non-DC → the basis serves DC templates only. Include one killing test each, through the dispatcher.
- B7. New POST/PUT/DELETE chat surfaces: run test_viewer_role_gate, test_write_surface_lock_policy, test_project_route_acl_policy, test_route_chat_disposition, test_golden_coverage, test_edit_card*, the confirmation-gate tests, test_tool_error_kind_manifest, plus the three `--check`s at the trial merge.
- B8. "No UX review": hold this only if the existing settings_edit card renders these fields with readable labels and units. Attach one screenshot of each card in the body. If it shows raw cids, route it to UX.
- B9. Mutants: one per gate on the chat path (card membership, digest compare, readback match parts, each refusal) and each dispatcher call site. List the survivors in the body.
