<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# LG-17: Prove bounded manual and AI library use across the existing workflow

Status: done (#3019, #3027)
Type: research-and-implementation
Priority: P1
Group: Shared
Blocked by: 01, 03; site-commercial-ux 05 L3 (in flight)
Model tier: sonnet
Size: M
Gated: no
Review: GK B + UX
Baseline: reconciled against master `2352fe91` on 2026-12-18; first written at `aba252d2`. Ticket numbers in Blocked by name files in this folder (`01` = LG-01).

## Reconciliation with master (2026-12-18)

PARTLY. #2844 added Save to Library for contracts, PPAs and connection agreements (`.scratch/site-commercial-ux/issues/05` L1/L2; `pypsa-gui/backend/services/library/project_copies.py`). SCU 05 L3 (update available) is in flight in a live session. Gap: per-collection Guided/Expert/AI coverage rows for each admitted collection. Start after SCU 05 L3 merges; do not touch its files while it is open. Boundary with outsourced Q (`outsource/tool-selection-pins`, briefed, not started): Q owns which core read tools survive the 128-tool cut and their pins in `harness/catalogue*`. LG-17-05 only checks that a new library tool's description keeps the existing discovery and results-walk regressions green; it does not change Q's core-tool set or pins. If Q is still open when LG-17 starts, LG-17 touches none of the files in Q's brief.

Every native and test anchor below resolves on `2352fe91`.

PR-SIZE-1 slices: PR1 the backend and chat journeys per collection (GK B); PR2 the Guided/Expert frontend coverage (UX). The plan GO confirms them.

## GK plan conditions that apply

From GK's plan OK on #713 (comment 6423480980):

- **C3 Pins.** Never repin a saved project, template or study except through LG-02's coordinated change (#747, done); any later repin is its own GK-reviewed ticket. Each new pack or regional version is a new immutable version; old versions keep their hashes byte for byte. LG-02-01 (a saved project pinned to an old pack keeps its values and hash) and LG-03-01 are mandatory regressions in every PR that touches a pack.
- **C9 Overlap.** Before starting, check `docs/agents/outsourced.md` and open PRs for the files you will touch.

## Observed gap (as of aba252d2)

A collection is not useful until users can understand applicability, preview it and apply it safely in Guided/Expert/chat without duplicate pages or false verification.

## Research assignment

For each admitted collection, which existing editor/step/companion tools support find, review, explicit use, pin and explain today, and what minimal consumer gap remains?

Candidate starting points, not import approval:

- Native ReferenceApplyDrawer, CommercialLibraryPage, profile upload and harness contracts; actual admitted records from each collection ticket.

Apply [the source protocol](../research-protocol.md). Deliver a field/source map, exact resource/rights evidence, bounded permitted fixture or extraction recipe, independent numerical/time/identity oracle, and a GO/NEEDS INFO/NO GO record for a specified consumer. Do not mark a candidate verified from a landing page. Desk research can prepare before dependencies; implementation completion needs all listed dependencies and any ticket-specific gates.

## Native anchors and bounded scope

- `pypsa-gui/frontend/src/pages/results/investment/ReferenceApplyDrawer.tsx`
- `pypsa-gui/frontend/src/pages/economics/CommercialLibraryPage.tsx`
- `pypsa-gui/frontend/src/layout/properties/AssetFields.tsx`
- `pypsa-gui/backend/harness/README.md`
- `pypsa-gui/backend/services/library/reference_apply.py`
- `pypsa-gui/backend/tests/test_chat_tools_library.py`

These are inspected anchors, not permission to rewrite whole directories. Before code, record an exact file allowlist including relevant tests, permitted new reference/fixture files and one release fragment. If a new route, item kind, engine, migration or out-of-scope path is needed, return a scope amendment for review. Check the outsourced register and open PR overlaps first.

## Implementation steps after admission and required plan gates

1. Create one coverage row per admitted collection: editor/workflow home, native read/apply/approval tool, version/source labels, completion warning and unavailable-field behavior. Implement incrementally after that collection is admitted; do not wait for all collections or build a new global dashboard.
2. Reuse current preview/apply paths and approvals; show source/money/technical applicability plus old/new fields. Explicitly preserve local edits, stale-project refusal, org isolation, denial/cancellation, and solve-safe reads. Only add native consumer/tool changes where the audit proves a gap.
3. Use offline scripted providers and actual HTTP/API/UI interactions to check explanations and evidence. New tool/route changes must pass bounded-tool discovery/ranking/journey, schema/argshape/handler, inventory and matrix checks; no model call is required.

## Planned acceptance tests — write first

| ID | Trigger | Required observation |
|---|---|---|
| LG-17-01 | Preview a reference while a solve is retained. | No input mutation or solve invalidation; source/applicability labels are visible. |
| LG-17-02 | Approve/deny/cancel a compatible edit in Guided, Expert and scripted chat. | Only approval mutates once; native read-back, receipt and version pin agree across modes. |
| LG-17-03 | Switch owner/project/component or edit locally after preview. | Stale/cross-scope apply refuses; no local edit is silently overwritten. |
| LG-17-04 | Ask for a numeric conclusion with partial tariff/unknown cost/no compatible source. | Assistant states exact missing evidence and does not invent a value or full total. |
| LG-17-05 | A new library tool description changes provider tool selection. | Discovery and results-walk regressions stay green; inventory is generated, never hand-edited. |

Regression anchors (locate renamed/equivalent tests during the current-master audit; do not invent execution):

- `test_library_reference_apply.py`
- `test_chat_tools_library.py`
- `test_vs2_results_walk_journey.py`
- `test_chat_tools_handler_dependencies.py`
- `test_chat_tools_argshape.py`
- `test_write_surface_lock_policy.py`
- `Frontend ReferenceApplyDrawer/LibraryReferences/CommercialLibraryPage coverage`

## Stop conditions and handoff

UX and harness/schema review apply to their changed paths. An offline scripted-provider journey is not a live paid-provider, full browser/device or engineering calibration claim.

Follow [spec.md](../spec.md) and [HANDOFF.md](../HANDOFF.md). Keep source, numerical values, semantics, applicability and approval evidence distinct. Record unresolved fields and safe fallbacks; software test success does not establish independent domain calibration. All five acceptance IDs remain planned until executed evidence is attached.

## Comments

PR1 (tests only, GK B (110) plan GO conditions T1-T6):

- T1 real HTTP route and real chat loop with the scripted provider; chat and HTTP cards compared with `==` on digest and rows. The chat receipt is only in the spilled preview, so the chat side asserts outcome and digest there.
- T2 each refusal asserts its literal kind: `reference_display_only` (battery; `battery_unavailable` is a read-view string, not an apply refusal), `reference_target_unsupported`, `reference_confirmation_needed`. `lifecycle_unavailable` is likewise a read-view string and has no apply refusal to pin. Mutants killed are listed in the PR body.
- T3 every refusal, deny, cancel and stale case asserts inputs, revision, provenance and undo depth unchanged.
- T4 the local edit lands after the digest is taken; apply returns 409 `edit_preview_stale`.
- Status: LG-17-01 to -04 covered by `test_lg17_library_journeys.py`; -05 by running the existing discovery tests unchanged. Not a live-provider claim.

Follow-ups (T6), one each:

- No chat tool for `series_semantics` or `library_updates`.
- `apply_library_reference` covers Generator and Link only.
- Series meta has no currency or product label.
- PR2 labels: `ReferenceApplyDrawer`/`LibraryReferences` show no version or `source_release` beyond the licence line.
- Not done: a two-org test for references (shipped common data, not org-scoped; item isolation stays in `test_chat_tools_library.py`). Project switch: the old card applies in another project with identical rows, so that case is `_pending`: the test records the outcome and asserts only that the switch happened and the first project is unmoved; ticket `17a-reference-card-binds-no-project-identity.md`.
