<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# LG-04: Add a small model-identified equipment and footprint reference subset

Status: done (closed at PR1, #2898: research record and characterisation tests; no value admitted; PR2 not pursued, owner decision LG04-NEXT)
Type: research-and-implementation
Priority: P1
Group: R1
Blocked by: 01, 02
Model tier: sonnet
Size: M
Gated: yes
Review: GK A (campus_assets); UX if the footprint editor changes
Baseline: reconciled against master `2352fe91` on 2026-12-18; first written at `aba252d2`. Ticket numbers in Blocked by name files in this folder (`01` = LG-01).

## Reconciliation with master (2026-12-18)

PARTLY. #712 (merged 2026-10-26) shipped optional footprint dimensions: `pypsa-gui/frontend/src/components/AssetFootprintEditor.tsx`, `asset_footprints` in `backend/services/site_service.py`. `.scratch/asset-footprints/implementation.md` says no sourced numeric default shipped. Gap: the model-identified OEM dimension/clearance and CapEx subset. #711 merged as a spec only; no scene-generation runtime exists.

Every native and test anchor below resolves on `2352fe91`.

PR-SIZE-1 slices: PR1 the cited campus_assets subset (GK A); PR2 the footprint/asset-library defaults in the frontend (UX). The plan GO confirms them.

## GK plan conditions that apply

From GK's plan OK on #713 (comment 6423480980):

- **C2 Money year.** Desk research can start now. Admitting or applying a monetary value needs LG-02 merged; it is (#747), so `02` is listed under Blocked by and is satisfied. A value with no money year says why in the ticket's delivery record.
- **C3 Pins.** Never repin a saved project, template or study except through LG-02's coordinated change (#747, done); any later repin is its own GK-reviewed ticket. Each new pack or regional version is a new immutable version; old versions keep their hashes byte for byte. LG-02-01 (a saved project pinned to an old pack keeps its values and hash) and LG-03-01 are mandatory regressions in every PR that touches a pack.
- **C4 Sources.** Every admitted value cites an exact edition/revision, its hash, and a row or cell. #491/#524 IDs enter only as aliases in the LG-01 register; those branches are never merged. A source with no rights record or no native consumer stays research-only (LG-01-03).
- **C5 Plan gate.** This ticket edits gridspine campus asset library (`gridspine/templates/data/campus_assets.yaml`, `campus_assets.py`). Send the reviewer a plan with an exact file allowlist and get a GO before writing code. GK's plan OK on #713 covers only the backlog and its order.
- **C9 Overlap.** Before starting, check `docs/agents/outsourced.md` and open PRs for the files you will touch.

## Observed gap (as of aba252d2)

Optional manual envelopes in #712 do not supply OEM dimensions. Some library proxies are assumptions and cannot be scaled universally by MW.

## Research assignment

Which actual template battery/inverter/genset/transformer models have reusable dimensional/nameplate evidence for EU/NAM applications?

Candidate starting points, not import approval:

- https://www.energy.ca.gov/programs-and-topics/programs/solar-equipment-lists
- https://www.regulations.doe.gov/certification-data/
- Exact OEM model/revision dimensional drawings and installation manuals selected from actual template needs; landing pages alone are insufficient.

Apply [the source protocol](../research-protocol.md). Deliver a field/source map, exact resource/rights evidence, bounded permitted fixture or extraction recipe, independent numerical/time/identity oracle, and a GO/NEEDS INFO/NO GO record for a specified consumer. Do not mark a candidate verified from a landing page. Desk research can prepare before dependencies; implementation completion needs all listed dependencies and any ticket-specific gates.

## Native anchors and bounded scope

- `gridspine/templates/data/campus_assets.yaml`
- `gridspine/templates/campus_assets.py`
- `pypsa-gui/frontend/src/site3d/assetLibrary.ts`
- `pypsa-gui/frontend/src/site3d/library/README.md`
- `pypsa-gui/frontend/src/site3d/assetLibrary.test.ts`

These are inspected anchors, not permission to rewrite whole directories. Before code, record an exact file allowlist including relevant tests, permitted new reference/fixture files and one release fragment. If a new route, item kind, engine, migration or out-of-scope path is needed, return a scope amendment for review. Check the outsourced register and open PR overlaps first.

## Implementation steps after admission and required plan gates

1. Rank classes/ratings by shipped example demand; select a bounded first subset with model/revision, units, rated conditions and explicit manufacturer-reported label. Research body dimensions, installed envelope, service clearance and land separately; record unavailable dimensions.
2. After rights/consumer review, add permitted reference fields to the existing catalogue/proxy seam. Read #712 at its current state: consume its schema only if merged, otherwise keep the collection reference-only and coordinate the dependency. Do not recreate its editor.
3. Use counted units or a documented configuration for sizing; explicit user envelopes retain priority. Reuse reference compare/apply and current Guided/Expert editors; fallback assumptions stay labelled. No full 3D generation from #711.

## Planned acceptance tests — write first

| ID | Trigger | Required observation |
|---|---|---|
| LG-04-01 | Convert a stated mm envelope and an independently specified unit count. | Expected metre dimensions/total area follow hand arithmetic; no inferred service clearance. |
| LG-04-02 | Scale 10 MW to 50 MW for an OEM unit. | Use documented count/configuration or refuse; never stretch all dimensions by five. |
| LG-04-03 | User has explicit dimensions and library edition changes. | Existing project dimensions stay unchanged until selected in an approved diff. |
| LG-04-04 | Dataset identifies an ESS model but has no dimensions or invalid ratings. | No fabricated footprint; missing or incompatible fields stay unavailable. |
| LG-04-05 | Preview/apply/reload a compatible record in Guided and Expert. | Shared native identity and source persist; preview leaves solve intact; denial changes nothing. |

Regression anchors (locate renamed/equivalent tests during the current-master audit; do not invent execution):

- `test_library_references.py`
- `test_library_reference_apply.py`
- `test_library_defaults_pack_campus_reference.py`
- `Frontend site3d/assetLibrary.test.ts; footprint tests from merged #712`

## Stop conditions and handoff

No redistribution without exact rights, no product suitability/compliance guarantee from CEC/DOE inclusion, no #712 branch rewrite. A merged #712 is an apply dependency.

Follow [spec.md](../spec.md) and [HANDOFF.md](../HANDOFF.md). Keep source, numerical values, semantics, applicability and approval evidence distinct. Record unresolved fields and safe fallbacks; software test success does not establish independent domain calibration. All five acceptance IDs remain planned until executed evidence is attached.

## Comments

- 2026-12-18 GK A (60) plan GO (allowlist: research note, characterisation tests, issue edit, one fragment; no synthetic fixture). Conditions: O1 every test goes through the real consumer (`site_service.asset_footprints`); a test with no consumer is recorded as "planned, no consumer", not written. O2 LG-04-03 asserts the stored and returned envelope literally. O3 a model-only record or invalid rating yields no footprint and a named reason. O4 per-source verdicts quote licence evidence or its absence with URL and fetch date; CEC's missing licence text and the DOE 403 stay NEEDS INFO. GK A (61) reviews the PR.
- 2026-12-18 Delivered in PR1: [research record](../research/lg04-oem-equipment-sources.md) (no value admitted) and `tests/gridspine/test_campus_assets_lg04.py` (LG-04-03 literal storage and no library link executed; LG-04-04 only its absence-of-link part: no dimension field, invalid rating refused by the loader). LG-04-01, -02, -05 and the O3 "named reason" path: planned, no consumer. PR2 (frontend defaults) not started: it needs a cleared source first.
