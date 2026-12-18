<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# LG-11: Admit exact EU and US historical wholesale-price products

Status: ready-for-agent
Type: research-and-implementation
Priority: P1
Group: R3
Blocked by: 01, 02, 03
Model tier: sonnet
Size: M
Gated: yes
Review: GK B
Baseline: reconciled against master `2352fe91` on 2026-12-18; first written at `aba252d2`. Ticket numbers in Blocked by name files in this folder (`01` = LG-01).

## Reconciliation with master (2026-12-18)

PARTLY. An ENTSO-E day-ahead fetch shipped (`pypsa-gui/backend/services/market_prices.py`, site-commercial-ux 06 S1): user token, per-zone/year cache, series into the Library. It averages PT15M/PT30M to hourly and binds no semantics; its live E2E waits on `ENTSOE_API_TOKEN` (ENTSOE-TOKEN-1). Gap: a US product, preserved source granularity and revision, and the LG-03 binding. Extend `market_prices.py`; do not build a second fetcher.

Every native and test anchor below resolves on `2352fe91`.

## GK plan conditions that apply

From GK's plan OK on #713 (comment 6423480980):

- **C2 Money year.** Desk research can start now. Admitting or applying a monetary value needs LG-02 merged; it is (#747), so `02` is listed under Blocked by and is satisfied. A value with no money year says why in the ticket's delivery record.
- **C3 Pins.** Never repin a saved project, template or study except through LG-02's coordinated change (#747, done); any later repin is its own GK-reviewed ticket. Each new pack or regional version is a new immutable version; old versions keep their hashes byte for byte. LG-02-01 (a saved project pinned to an old pack keeps its values and hash) and LG-03-01 are mandatory regressions in every PR that touches a pack.
- **C4 Sources.** Every admitted value cites an exact edition/revision, its hash, and a row or cell. #491/#524 IDs enter only as aliases in the LG-01 register; those branches are never merged. A source with no rights record or no native consumer stays research-only (LG-01-03).
- **C5 Plan gate.** This ticket edits library series store and the ENTSO-E fetch (`series_store.py`, `series_io.py`, `services/market_prices.py`). Send the reviewer a plan with an exact file allowlist and get a GO before writing code. GK's plan OK on #713 covers only the backlog and its order.
- **C9 Overlap.** Before starting, check `docs/agents/outsourced.md` and open PRs for the files you will touch.

## Observed gap (as of aba252d2)

Generic price CSVs lack a reliable product/node/currency/time-revision contract. German DA changed to 15-minute products in October 2025.

## Research assignment

Can one German day-ahead zone product and one CAISO DAM product be represented by existing monetary consumers with exact temporal/currency semantics?

Candidate starting points, not import approval:

- https://www.smard.de/en/15-minute-wholesale-prices-available-218078
- https://www.smard.de/en/all-about-our-data-download-section-210130
- Official CAISO OASIS DAM product documentation and exact bounded node/product resource from #524 LIB02.

Apply [the source protocol](../research-protocol.md). Deliver a field/source map, exact resource/rights evidence, bounded permitted fixture or extraction recipe, independent numerical/time/identity oracle, and a GO/NEEDS INFO/NO GO record for a specified consumer. Do not mark a candidate verified from a landing page. Desk research can prepare before dependencies; implementation completion needs all listed dependencies and any ticket-specific gates.

## Native anchors and bounded scope

- `pypsa-gui/backend/services/library/series_store.py`
- `pypsa-gui/backend/services/library/series_io.py`
- `pypsa-gui/backend/services/library/export_series.py`
- `pypsa-gui/backend/services/library/template_series.py`
- `pypsa-gui/backend/models/commercial.py`

These are inspected anchors, not permission to rewrite whole directories. Before code, record an exact file allowlist including relevant tests, permitted new reference/fixture files and one release fragment. If a new route, item kind, engine, migration or out-of-scope path is needed, return a scope amendment for review. Check the outsourced register and open PR overlaps first.

## Implementation steps after admission and required plan gates

1. Select exact zone/node, DA/RT, total/component, currency, interval labels/duration/timezone and revision/finality. Start with one day plus DST transition samples before a bounded full-year record. Preserve source granularity; do not assume a uniform hourly calendar.
2. Build pure fixture-driven parsers into existing series storage with ticket 03 semantic bindings. Refuse duplicates, gaps, incompatible units, missing currency/product and unsupported native consumers; negative prices remain valid.
3. Where a consumer requires resampling, specify an explicit duration/energy-preserving policy and an independent cashflow oracle. Historical prices are not a forecast or a present customer offer. No live refresh on project open.

## Planned acceptance tests — write first

| ID | Trigger | Required observation |
|---|---|---|
| LG-11-01 | Parse interval-ending versus interval-start data. | Expected UTC timestamps and durations match an explicit independent table. |
| LG-11-02 | Parse spring/autumn DST and negative values. | No lost/duplicate physical intervals; negative prices persist. |
| LG-11-03 | Mix CAISO nodes or DAM and RT components. | Product mismatch refuses; total is not accidentally summed with components. |
| LG-11-04 | Price a fixed 15-minute MWh trace. | Independent price-times-energy cost matches units and declared currency. |
| LG-11-05 | A final/revised edition changes semantics or values. | A new candidate/version is created; pinned project data remains unchanged. |

Regression anchors (locate renamed/equivalent tests during the current-master audit; do not invent execution):

- `test_library_series_store.py`
- `test_library_export_series.py`
- `test_settlement_references.py`
- `test_template_price_series.py`
- `test_settlement_inputs.py`

## Stop conditions and handoff

No guessed interval labels, automatic USD/EUR conversion, unreviewed upsampling or rounding milliseconds. Native consumer compatibility is a gate before monetary apply.

Follow [spec.md](../spec.md) and [HANDOFF.md](../HANDOFF.md). Keep source, numerical values, semantics, applicability and approval evidence distinct. Record unresolved fields and safe fallbacks; software test success does not establish independent domain calibration. All five acceptance IDs remain planned until executed evidence is attached.
