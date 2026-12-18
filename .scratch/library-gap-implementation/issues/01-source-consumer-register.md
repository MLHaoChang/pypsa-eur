<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# LG-01: Reconcile the source-to-consumer register and shipped state

Status: in-review (PR open; set done on merge)
Type: research-and-implementation
Priority: P0
Group: R0
Blocked by: none
Model tier: sonnet
Size: M
Gated: no
Review: GK B
Baseline: reconciled against master `2352fe91` on 2026-12-18; first written at `aba252d2`. Ticket numbers in Blocked by name files in this folder (`01` = LG-01).

## Reconciliation with master (2026-12-18)

OPEN. No source/field/consumer/rights/status register exists. `.scratch/gridspine-library-eu/source-register.json` is unchanged since aba252d2. Since then: tariff currency stamping landed (gridspine-library-eu 01–05: #1259, #1279, #1290, #1350), packs 2026-10-26 … 2026-12-13 and regional `2026-10-26+{uk,us_federal,ca_federal}` were added, five common PPA/CfD contract items (`common_items/contract/eu-*.json`, illustrative) and an ENTSO-E day-ahead fetch (`pypsa-gui/backend/services/market_prices.py`) shipped. The register maps all of these.

Every native and test anchor below resolves on `2352fe91`.

## GK plan conditions that apply

From GK's plan OK on #713 (comment 6423480980):

- **C1 Rebaseline.** Record the master SHA you audit and regenerate `baseline/native-inventory.json` there before quoting any count. The 308 rows / 96 variants / 379 tests stay labelled as aba252d2 observations.
- **C4 Sources.** Every admitted value cites an exact edition/revision, its hash, and a row or cell. #491/#524 IDs enter only as aliases in the LG-01 register; those branches are never merged. A source with no rights record or no native consumer stays research-only (LG-01-03).
- **C9 Overlap.** Before starting, check `docs/agents/outsourced.md` and open PRs for the files you will touch.

## Observed gap (as of aba252d2)

Original EU documents and research PRs describe some already-shipped readers/apply paths as future work. Source counts overlap and do not state field-level implementation or rights.

## Research assignment

Which exact source editions supply each advertised native parameter, which records are still assumed, and which source-to-consumer links are missing?

Candidate starting points, not import approval:

- Existing .scratch/gridspine-library-eu/{source-register.json,parameter-map.json,IMPLEMENTATION.md,HANDOFF.md}
- Existing .scratch/gridspine-library-research/terms/clearances.json; research PRs #491 and #524

Apply [the source protocol](../research-protocol.md). Deliver a field/source map, exact resource/rights evidence, bounded permitted fixture or extraction recipe, independent numerical/time/identity oracle, and a GO/NEEDS INFO/NO GO record for a specified consumer. Do not mark a candidate verified from a landing page. Desk research can prepare before dependencies; implementation completion needs all listed dependencies and any ticket-specific gates.

## Native anchors and bounded scope

- `.scratch/gridspine-library-eu/IMPLEMENTATION.md`
- `.scratch/gridspine-library-research/terms/clearances.json`
- `pypsa-gui/backend/services/library/reference_catalogue.py`
- `pypsa-gui/backend/services/library/defaults_pack`
- `pypsa-gui/backend/services/library/common_items`

These are inspected anchors, not permission to rewrite whole directories. Before code, record an exact file allowlist including relevant tests, permitted new reference/fixture files and one release fragment. If a new route, item kind, engine, migration or out-of-scope path is needed, return a scope amendment for review. Check the outsourced register and open PR overlaps first.

## Implementation steps after admission and required plan gates

1. Generate a reproducible bounded inventory from native packs, EU references, common items, campus YAML and template/study pins; preserve source IDs with explicit aliases to unmerged research IDs.
2. Store a source/field/consumer/rights/status register and annotate historical research statements with current code/test anchors; keep historical evidence intact. Track missing, benchmark-only, partial, reference-available, approved-apply and calibrated separately.
3. Record refresh policy per source: inspect a new edition, diff fields/basis/rights, review and publish a new immutable version; never auto-repin saved projects. Update this queue only with observed evidence.

## Planned acceptance tests — write first

| ID | Trigger | Required observation |
|---|---|---|
| LG-01-01 | Inventory deduplicates aliases without summing #491/#524 entries. | Counts reconcile to their own source/variant/row units and duplicate IDs are rejected. |
| LG-01-02 | Current reference apply and both partial TenneT records are mapped to code. | Register reports shipped apply and partial tariffs, not future-only or complete billing. |
| LG-01-03 | A source version has no native consumer or no rights record. | It is research/unavailable for apply, never admitted from its URL alone. |
| LG-01-04 | A new edition is detected. | An update candidate is recorded; existing project hashes/pins and values remain unchanged. |
| LG-01-05 | Re-run the extractor on identical native files. | Stable sorted output and hashes; changed source edition is a visible diff. |

Regression anchors (locate renamed/equivalent tests during the current-master audit; do not invent execution):

- `test_library_defaults_pack.py`
- `test_library_references.py`
- `test_library_common_tariff.py`
- `test_library_bundle_pins.py`

## Stop conditions and handoff

Do not build a second catalogue service or ingest new values. Conflicting ownership or current implementation requires a named reconciliation item.

Follow [spec.md](../spec.md) and [HANDOFF.md](../HANDOFF.md). Keep source, numerical values, semantics, applicability and approval evidence distinct. Record unresolved fields and safe fallbacks; software test success does not establish independent domain calibration. All five acceptance IDs remain planned until executed evidence is attached.

## Completion record (2026-12-18)

- Audited master `3072b4f58e59f7367b89e1873585915521d61494`; inventory regenerated there (latest generic `2026-12-13`: 415 rows, 112 technologies, 27 pack versions, 24 reference snapshots, 7 common items). The aba252d2 file is kept as `baseline/native-inventory-aba252d2.json`; the generator reproduced its 308/96/240/68 on `2026-10-25`.
- Allowlist used: `.scratch/library-gap-implementation/register/{build_register.py,README.md,source-consumer-register.json}`, `baseline/{native-inventory.json,native-inventory-aba252d2.json,README.md}`, this file, `pypsa-gui/backend/tests/test_library_source_register.py`, one release fragment. No file in the open PRs' lists or `docs/agents/outsourced.md` rows was touched.
- Acceptance LG-01-01…05 executed in `test_library_source_register.py` (5 passed). Tests were written after the generator, not red-first.
- Findings: 36 research records plus 2 native extras; 31 remain `research_only` with no consumer. One reconciliation item: `TECHNOLOGY-DATA` is applied by the defaults pack but has no clearance under its id or aliases (`LG01-R1`). Six clearance keys map to no research record (`clearances_without_a_research_record`).
- Not done: no online rights re-check, no new edition probe, no value ingest, no `calibrated` status. Next tickets: LG-03, then LG-05/04/06/07/18/14/19.
