<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# LG-07: Expand hydrogen technical, O&M and replacement references

Status: in-review (PR open; see Delivery record)
Type: research-and-implementation
Priority: P1
Group: R2
Blocked by: 01, 02
Model tier: sonnet
Size: M
Gated: yes
Review: GK B
Baseline: reconciled against master `2352fe91` on 2026-12-18; first written at `aba252d2`. Ticket numbers in Blocked by name files in this folder (`01` = LG-01).

## Reconciliation with master (2026-12-18)

OPEN. `electrolysis.investment.*` rows are unchanged; efficiency 0.6217 is still assumed. Fuel cells (SOFC/PEMFC stack rows from DEA via technology-data v0.14.0) were added, not electrolysers.

Every native and test anchor below resolves on `2352fe91`.

## GK plan conditions that apply

From GK's plan OK on #713 (comment 6423480980):

- **C2 Money year.** Desk research can start now. Admitting or applying a monetary value needs LG-02 merged; it is (#747), so `02` is listed under Blocked by and is satisfied. A value with no money year says why in the ticket's delivery record.
- **C3 Pins.** Never repin a saved project, template or study except through LG-02's coordinated change (#747, done); any later repin is its own GK-reviewed ticket. Each new pack or regional version is a new immutable version; old versions keep their hashes byte for byte. LG-02-01 (a saved project pinned to an old pack keeps its values and hash) and LG-03-01 are mandatory regressions in every PR that touches a pack.
- **C4 Sources.** Every admitted value cites an exact edition/revision, its hash, and a row or cell. #491/#524 IDs enter only as aliases in the LG-01 register; those branches are never merged. A source with no rights record or no native consumer stays research-only (LG-01-03).
- **C5 Plan gate.** This ticket edits finance (`services/finance/replacements.py`), EU references and the energy-hub templates. Send the reviewer a plan with an exact file allowlist and get a GO before writing code. GK's plan OK on #713 covers only the backlog and its order.
- **C9 Overlap.** Before starting, check `docs/agents/outsourced.md` and open PRs for the files you will touch.

## Observed gap (as of aba252d2)

AEC/PEM references do not cover every plant/stack/BOP/pressure/life boundary, and cost projections can mix input/output and LHV/HHV bases.

## Research assignment

Which exact DEA/H2A cases support one AEC or PEM configuration and its native electrical, production, cost and replacement fields?

Candidate starting points, not import approval:

- https://ens.dk/technologydata
- https://www.hydrogen.energy.gov/program-areas/systems-analysis/h2a-analysis
- https://www.pnnl.gov/projects/esgc-cost-performance

Apply [the source protocol](../research-protocol.md). Deliver a field/source map, exact resource/rights evidence, bounded permitted fixture or extraction recipe, independent numerical/time/identity oracle, and a GO/NEEDS INFO/NO GO record for a specified consumer. Do not mark a candidate verified from a landing page. Desk research can prepare before dependencies; implementation completion needs all listed dependencies and any ticket-specific gates.

## Native anchors and bounded scope

- `pypsa-gui/backend/services/library/europe_reference.py`
- `pypsa-gui/backend/services/library/reference_catalogue.py`
- `pypsa-gui/backend/project_templates/eh_templates.py`
- `pypsa-gui/backend/project_templates/eh_staged_hubs.py`
- `pypsa-gui/backend/services/finance/replacements.py`

These are inspected anchors, not permission to rewrite whole directories. Before code, record an exact file allowlist including relevant tests, permitted new reference/fixture files and one release fragment. If a new route, item kind, engine, migration or out-of-scope path is needed, return a scope amendment for review. Check the outsourced register and open PR overlaps first.

## Implementation steps after admission and required plan gates

1. Extract one configuration with input-MWel versus output-MWH2, LHV/HHV, stack/plant boundary, pressure, water/cooling/compression auxiliaries, fixed/variable O&M, technical/economic life and stack replacement. Record projection/vintage and original money year.
2. Map each admitted field to existing reference/asset/finance consumers. Keep unsupported auxiliaries and process constraints visible rather than automatically wiring new loads. H2A is a model case, not a current quote or replacement finance engine.
3. Add versioned read-only comparison and only source-compatible reviewed native apply. Independently calculate production, parasitic energy and replacement-cost bounds for the chosen example; do not double count compressor or BOP costs.

## Planned acceptance tests — write first

| ID | Trigger | Required observation |
|---|---|---|
| LG-07-01 | Convert stated electrolyser electricity input and H2 output. | Hand efficiency/production calculation matches on the declared LHV/HHV basis. |
| LG-07-02 | A source quotes output kW but target expects input kW. | Explicit documented conversion or refusal; no same-number copy. |
| LG-07-03 | Stack life differs from plant life and replacement cost excludes BOP. | Replacement schedule/cashflow resets only the supported component, without a second full-plant cost. |
| LG-07-04 | Compression or cooling is outside the source boundary. | Exclusion is visible; no fabricated parasitic demand. |
| LG-07-05 | A projected cost and a current measured value are compared. | Distinct scenario/edition labels and currency-year basis; no automatic template reprice. |

Regression anchors (locate renamed/equivalent tests during the current-master audit; do not invent execution):

- `test_library_europe_reference.py`
- `test_library_reference_apply.py`
- `test_finance_replacements.py`
- `test_energy_hub_templates.py`
- `test_energy_hub_template_staged.py`

## Stop conditions and handoff

No assumed industrial recipe, ammonia conversion or control model from electrolyser reference cells. Any new process or finance engine behavior needs its own plan decision.

Follow [spec.md](../spec.md) and [HANDOFF.md](../HANDOFF.md). Keep source, numerical values, semantics, applicability and approval evidence distinct. Record unresolved fields and safe fallbacks; software test success does not establish independent domain calibration. All five acceptance IDs remain planned until executed evidence is attached.

## Comments

### GK B plan GO with conditions (2026-12-18)

- G1 rights: cite owner clearance DEA-FUELS (`clearances.json`, common, 2026-10-21; workbook `https://ens.dk/media/6444/download`, sha256 `07ac3ef1…ffee`), not LG20-CLEAR. Attribution and `.license` follow the existing eu-dea-2026-08 wording. Each value carries sheet, cell, edition and money year.
- G2 native consumer: no loader read only by tests. Wired as a separate display-only `lifecycle` key of `reference_detail`; the existing comparison stays byte-equal (pinned in tests). Added to allowlist: `reference_catalogue.py`, `smoke/check_bundle.py`. A route, frontend or `reference_apply` change needs a scope amendment.
- G3 register: run `build_register.py --check` at the PR head; rebuild in the same PR if stale.
- G4 pins: own `_LIFECYCLE_SHA256`; existing constant and `eu-dea-2026-08.json` byte-equal; a wrong or missing new file refuses only the new loader (tested).
- G5: no "upper bound" claim. r28 is shown as "stack share of the 2025 investment (EUR2020/kW input); not a replacement quote; DEA publishes no replacement cost (note P)". Replacement cost stays `not_established`.
- G6: loader, model and refusal live in `europe_reference.py`, separate from the existing ones.
- G7 tests: literal hand values; refusals name the missing basis; LG-07-03 uses `replacements.schedule` read-only (no edit of `replacements.py`); any "current measured" value is a labelled fixture; one test and one killed mutant per refusal; run regressions plus `test_packaging_requirements`; mutants with survivors in the PR body.

## Delivery record

- Source: DEA renewable-fuels workbook, sheets `80 AEC 100 MW` and `80 PEMEC 100 MW`, columns C..G (2025, 2030, 2035, 2040, 2050), EUR 2020 real. H2A and PNNL stay research-only (no rights record).
- Shipped (display only): `reference_data/eu-dea-2026-08-h2-lifecycle.json` (+ `.license`), loader and `h2_output_mw_to_input_mw` in `europe_reference.py`, `lifecycle` key in `reference_detail`, bundle list line, README section, extraction recipe `.scratch/gridspine-library-eu/build_dea_h2_lifecycle.py`.
- Acceptance: LG-07-01..05 executed in `tests/test_library_electrolyser_lifecycle.py`. Passing software tests are not independent domain calibration.
- Unresolved, safe fallbacks: stack replacement cost (`not_established`; DEA note P); compression and cooling electricity (not stated separately, no parasitic demand derived); variable O&M (source `-`); full-load hours used to turn the stack interval into years are a test fixture, not a source value. No template, pack or finance engine behaviour changed.
- Register: `build_register.py --check` with the register's own master `3072b4f5` is clean at this head. With master `8c52627a` it is stale on master itself (before this change), so no rebuild here; the live LG-20b rebuild owns that.
- Pre-existing failure, also on master: `test_packaging_requirements.py::test_openpyxl_parses_uploads_with_defusedxml_in_this_environment`.
- GK B OK at daa175c6 (non-blocking follow-ups): (1) the extractor now checks each row's label text and the pinned workbook hash, so a re-extraction from a moved sheet fails loudly; the output is byte-equal to the shipped file. (2) The LG-07-03 fixture is named a fixture, not a quote. (3) LG-07-05 now asserts on the shipped JSON (no measured basis anywhere) instead of comparing a literal with itself. (4) The "stack-only total efficiency" guard is structural (the loader exposes only the stack+BOP efficiency cells), not a refusal; accepted. (5) The new source and consumer are to be registered in the next register rebuild (LG-20b).
- CI on daa175c6 found `tests/test_energy_hub_class_c_authoring.py::test_bundle_check_requires_the_pack_at_the_frozen_root` needs the new data file in its fake frozen root (a one-line test update, added to the allowlist).
