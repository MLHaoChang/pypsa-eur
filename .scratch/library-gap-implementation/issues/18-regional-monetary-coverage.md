<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# LG-18: Expand local-currency cost/O&M coverage without EUR substitution

Status: done
Type: research-and-implementation
Priority: P1
Group: R0/R2
Blocked by: 01, 02
Model tier: sonnet
Size: M
Gated: yes
Review: GK B
Baseline: reconciled against master `2352fe91` on 2026-12-18; first written at `aba252d2`. Ticket numbers in Blocked by name files in this folder (`01` = LG-01).

## Reconciliation with master (2026-12-18)

OPEN. Each regional `values.csv` (`2026-10-26+uk`, `+us_federal`, `+ca_federal`) still has the same rows as 10-21/10-22 (uk 9, ca_federal 9, us_federal 6).

Every native and test anchor below resolves on `2352fe91`.

## GK plan conditions that apply

From GK's plan OK on #713 (comment 6423480980):

- **C2 Money year.** Desk research can start now. Admitting or applying a monetary value needs LG-02 merged; it is (#747), so `02` is listed under Blocked by and is satisfied. A value with no money year says why in the ticket's delivery record.
- **C3 Pins.** Never repin a saved project, template or study except through LG-02's coordinated change (#747, done); any later repin is its own GK-reviewed ticket. Each new pack or regional version is a new immutable version; old versions keep their hashes byte for byte. LG-02-01 (a saved project pinned to an old pack keeps its values and hash) and LG-03-01 are mandatory regressions in every PR that touches a pack.
- **C4 Sources.** Every admitted value cites an exact edition/revision, its hash, and a row or cell. #491/#524 IDs enter only as aliases in the LG-01 register; those branches are never merged. A source with no rights record or no native consumer stays research-only (LG-01-03).
- **C5 Plan gate.** This ticket edits finance packs (`services/finance/packs/*.py`) and regional defaults packs. Send the reviewer a plan with an exact file allowlist and get a GO before writing code. GK's plan OK on #713 covers only the backlog and its order.
- **C7 No EUR fallback.** Missing local-currency data refuses, by name. Never convert or substitute EUR silently. This ticket also carries LG-02-05, which #747 did not cover.
- **C9 Overlap.** Before starting, check `docs/agents/outsourced.md` and open PRs for the files you will touch.

## Observed gap (as of aba252d2)

CA/UK/US regional overlays each expose only 10 cost-value rows and explicitly list 90 unpriced monetary keys; the old EU base needs coordinated correction.

## Research assignment

Which high-use missing keys have exact regional technical/cost sources and consistent money/scale boundaries, rather than an unjustified FX conversion?

Candidate starting points, not import approval:

- Existing regional source_cells.csv and parameter-gap records; official selected US ATB/DOE, Canadian federal/provincial and UK primary technology references.
- DEA supports EU references but does not by itself establish a local installed USD/CAD/GBP cost.

Apply [the source protocol](../research-protocol.md). Deliver a field/source map, exact resource/rights evidence, bounded permitted fixture or extraction recipe, independent numerical/time/identity oracle, and a GO/NEEDS INFO/NO GO record for a specified consumer. Do not mark a candidate verified from a landing page. Desk research can prepare before dependencies; implementation completion needs all listed dependencies and any ticket-specific gates.

## Native anchors and bounded scope

- `pypsa-gui/backend/services/library/defaults_pack`
- `pypsa-gui/backend/services/library/defaults_pack/pricing.py`
- `pypsa-gui/backend/services/finance/packs/us_federal.py`
- `pypsa-gui/backend/services/finance/packs/ca_federal.py`
- `pypsa-gui/backend/tests/test_library_defaults_pack_regional.py`

These are inspected anchors, not permission to rewrite whole directories. Before code, record an exact file allowlist including relevant tests, permitted new reference/fixture files and one release fragment. If a new route, item kind, engine, migration or out-of-scope path is needed, return a scope amendment for review. Check the outsourced register and open PR overlaps first.

## Implementation steps after admission and required plan gates

1. Rank unpriced keys by actual template/library use and cost sensitivity, grouping technical nonmonetary rows separately. Select a small first subset of local investment/fixed/variable O&M rows with exact scope, scale, original money year and projection year.
2. After ticket 02, emit new immutable regional versions and source-cell records using the existing overlay builder/validator. Preserve old versions and unpriced lists for all remaining gaps. Explicit FX conversion, if ever justified, is a separate declared assumption, not a local sourced quote.
3. Check selected source values and currency/year/refusal behavior independently. Do not import tax/incentive rules or overwrite finance packs merely because technology cost is updated.

## Planned acceptance tests — write first

| ID | Trigger | Required observation |
|---|---|---|
| LG-18-01 | A high-use local monetary row has an admitted source. | Exact source value/unit/conversion appears in a new regional version only. |
| LG-18-02 | A monetary key is still missing locally. | Existing explicit refusal stays effective; no EUR row or zero is substituted. |
| LG-18-03 | A technical row is reusable across regions. | It retains technical applicability and does not acquire a fabricated local price. |
| LG-18-04 | New overlay is rebuilt on the corrected EU base. | Its inherited source/year labels and manifest are consistent without rewriting old overlays. |
| LG-18-05 | Compare a future-year scenario and a base-year cost. | Projection year is distinct from money year and any conversion has an independent oracle. |
| LG-02-05 | Construct a new regional example (moved from LG-02, GK C7). | Correct EU base/provenance is selected; absent local monetary data never falls back to EUR. |

Regression anchors (locate renamed/equivalent tests during the current-master audit; do not invent execution):

- `test_library_defaults_pack_regional.py`
- `test_library_defaults_pack_pricing.py`
- `test_library_defaults_pack_money_year.py`
- `test_finance_packs.py`

## Stop conditions and handoff

No promise to fill all 90 keys; public evidence may remain absent. Finance-policy and money-year decisions stay separate from dataset enrichment.

Follow [spec.md](../spec.md) and [HANDOFF.md](../HANDOFF.md). Keep source, numerical values, semantics, applicability and approval evidence distinct. Record unresolved fields and safe fallbacks; software test success does not establish independent domain calibration. All five acceptance IDs remain planned until executed evidence is attached.

## Delivery record (2026-12-19, baseline master `1468f8a1`)

- Plan GO: GK B (108), conditions L1–L9; allowlist amended in the PR body with `test_energy_hub_class_c_authoring.py`, `test_library_defaults_pack_regional.py` and `test_library_defaults_pack_typed_units.py` (existing version lists / "latest" constants moved to `2026-12-20`) and the register regeneration.
- Research: `.scratch/library-gap-implementation/lg18/research-record.md` (source hashes re-verified; GO for CCGT in uk, ca_federal, us_federal; NEEDS INFO for scgt, battery, electrolysis, heat, campus keys and CCGT efficiency/start cost; NO FX anywhere).
- Shipped: `versions/2026-12-20+{uk,ca_federal,us_federal}` (old rows byte-identical; ccgt overnight, fom_share, vom, lifetime where stated), 3 identity unit conversions in `loader.py`, 3 new hash pins, `check_bundle.py` paths, README. Build: `lg18/make_regional_2026-12-20.py`.
- Tests: `test_library_defaults_pack_regional_ccgt.py` (LG-18-01..05, LG-02-05, L1/L3/L5/L7/L8); red before the data/loader change, green after. Regressions green: regional, pricing, money_year, typed_units (incl. LG-02-01), finance_packs, source_register, library_series_semantics (LG-03-01), energy_hub_class_c_authoring.
- Limits: no independent domain calibration; US ccgt interconnection share not separable; ~85 other monetary keys remain unpriced regionally by design.
