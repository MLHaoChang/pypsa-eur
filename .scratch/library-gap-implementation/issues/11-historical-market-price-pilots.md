<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# LG-11: Admit exact EU and US historical wholesale-price products

Status: done; slice 1 (EU ENTSO-E) done (#2906); slice 2 (CAISO OASIS parser and route) delivered; the UI follow-up delivered (below)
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

## Comments

### 2026-12-18 GK B (104) plan GO with conditions (slice 1)

- H1: slice 1 is EU only (ENTSO-E A44 day-ahead). `caiso_oasis.py` and its fixtures move to slice 2, which waits for a CAISO clearance (none in `clearances.json`). LG-11-03's CAISO half (DAM vs RT, total vs components) is therefore slice 2.
- H2: native mode keeps master's curveType rules (A03 repeats; refuse a gap only under A01); refuses unknown curve, duplicate positions, positions beyond the count, overlapping periods; a mixed-resolution document refuses; no resampling. DST test: 92 and 100 quarter-hours against a literal table, plus a negative price.
- H3: the legacy hourly path and its meta stay byte-identical (literal hashes pinned); opt-in adds keys only when set.
- H4: consumer is `lp_bindings.align_to_snapshots` (finer series is averaged per snapshot step, coarser held); the production caller is the day-ahead route with `native=true`. A test per path.
- H5: revision carries fetch date, A44 mRID/revisionNumber/created and content sha256; ENTSOE-DA is user-fetched, never `common_shipped`; the register is rebuilt with `build_register.py`; all fixtures synthetic.
- H6: `series_store.py` / `series_io.py` only after a red test shows an hourly assumption (named to GK B first). `parse_a44`/`land` signatures are unchanged.
- H7: mutate every new refusal and the default-path branch; survivors go in the PR body.

### 2026-12-19 GK B (107) plan GO with conditions (UI follow-up)

C1 download date is the UTC date (default and max), fixed-clock test east of UTC; C2 `can_fetch` is not the gate: show every server refusal (400/422 `{kind,message}`, 409 lock, 403 viewer; string or dict), never an object, path or stack; C3 success line typed from `CaisoOut`, fixture of the real shape, fixed copy only for "nominal USD/MWh" and DAM day-ahead / RTM other; C4 raw File body, no client size cap, button disabled in flight; C5 register only via `build_register.py`, `--check` and `test_library_source_register.py` at a trial merge; C6 UX shots through UX review, backend changes as scope amendments. Amendment accepted: route-parity fragment (limitations, `binary-transfer`).

### 2026-12-19 UX (56) plan GO (UI follow-up)

Mirror the ENTSO-E fieldset; market in words ("Day-ahead (DAM)", "Real-time (RTM)"), ISO dates, plain node label with format hint; refusals inline opening with the field label and naming an action; viewer: disabled controls with the read-only reason as visible text once; success item in the list plus a clearing `role="status"`; light and dark `.small.png` shots (writer empty, imported, refused, viewer).

### Slice 1 delivery record

- Executed: LG-11-01, -02, -04, -05 and the EU half of -03 (zone/product/currency refusal, bind-time product/currency refusal) in `tests/test_price_products.py`, red before green. The CAISO half of LG-11-03 and the US parser are slice 2.
- Money year: nominal EUR/MWh, `currency_year` not applicable (basis `nominal`).
- Consumer: `lp_bindings.align_to_snapshots` (finer series averaged per snapshot step, equal to the energy-weighted mean for equal-length steps). Producer: `POST .../market-prices/day-ahead` with `native: true`.
- Unresolved: CAISO rights and node/product; live ENTSO-E probe still needs `ENTSOE_API_TOKEN` (ENTSOE-TOKEN-1). Fixtures are synthetic.
- Next: LG-11 slice 2 (done, below).

### 2026-12-19 GK B (105) plan GO with conditions (slice 2)

K1 allowlist (plus `services/_project_write_rules.py`, one row the viewer-role table requires); K2 untrusted-input bounds; K3 route policy fragments; K4 production caller; K5 resolution statements; K6 RTM stays `other`; K7 refusals each tested and mutated; K8 layout risk accepted as declared; K9 register user-scoped.

### Slice 2 delivery record

- Owner decision LG11-CAISO-CLEAR (2026-12-19 03:12Z, user-scoped only): the user downloads their own OASIS file; the app makes no CAISO request; no CAISO value ships; every fixture is synthetic.
- Shipped: `services/caiso_oasis.py` (`parse_lmp`, `native_semantics`, `store`), `POST /api/projects/{name}/market-prices/caiso-oasis` (raw CSV or one-CSV zip as the body; writer-gated and lock-checked like day-ahead), `tests/test_caiso_oasis.py`, one register row `CAISO-OASIS-LMP` (rebuilt with `build_register.py`).
- Executed: the CAISO half of LG-11-03 (DAM vs RTM, total vs components) and the US parser. DAM binds as `day_ahead`, USD/MWh, nominal, PT1H, period-start UTC; RTM binds as `other` (so `monetary_refusal` refuses it as day-ahead; no new product).
- Resolution: DAM held onto 15-minute snapshots re-aggregates to the source with `==`; the stored locator states source resolution, segment and boundary. RTM 5-minute averaged to hourly is labelled RESAMPLE (equal steps, time-weighted, whole hours only; a partial-hour window refuses).
- Total vs components: tolerance 0.01 $/MWh (literal); the total is the LMP row, never summed; components are checked, not stored.
- Layout risk (K8): columns and LMP_TYPE/XML_DATA_ITEM values are pinned from OASIS Interface Specification v5.1.2 (sha256 b68b557bb5b315bcef3499792a8f566b55970ba0cd95ed0b60b1edc4b61e5ca8) and are UNVERIFIED against a real file; a missing column refuses naming it. The user's first real download is the live check.
- Money year: nominal USD/MWh, `currency_year` not applicable.
- Register: `admission: research_only` (the register requires it for a link at `missing`), rights record LG11-CAISO-CLEAR (user-scoped), not consumed (K4 b): no UI or chat path calls the route.
- UI follow-up (acceptance test, verbatim): in the market-prices panel of Results, Investment, Library, a user picks market (DAM or RTM), types the OASIS node, chooses a downloaded CSV or zip and a download date; the series appears in the Library with its semantics; a refused file shows the refusal message; a viewer sees the control disabled. Delivered by the UI follow-up below.
- Not done: any CAISO value, fetch or fixture from real data; PRC_RTPD_LMP; version 2 (GHG) files (refused).

### UI follow-up delivery record

- Shipped: `CaisoOasisPrices.tsx` (Library browser, under the ENTSO-E day-ahead panel): market (DAM/RTM), OASIS node, downloaded CSV or zip, download date; `marketPricesApi.uploadCaisoOasis` posts the file as the raw body to the slice 2 route (no second fetcher). Success names the stored series, market, node, row range, step and semantics (DAM day-ahead, RTM not day-ahead; USD/MWh nominal); a refusal shows the server's message; a viewer (`can_fetch` false or read-only project) sees the fieldset disabled with the existing reason.
- Tests: `CaisoOasisPrices.test.tsx`, `marketPrices.test.ts` (writer upload, RTM wording, refused file, viewer, read-only).
- Register: `CAISO-OASIS-LMP` moved from `research_only` to `user_scoped` (link `partial`, the UI consumes the route), rebuilt with `build_register.py` at master `524ca9e4` (LG11-CAISO-CLEAR).
- Unchanged: the layout risk (K8): a real OASIS file is still unverified; the user's first download is the live check. No backend change.

### Market-prices panels polish delivery record (#2965 reviewers' follow-ups)

- Done 1: the CAISO route's `caiso_missing_column` refusal carries `columns` (a list); the panel shows that list, not text parsed from the message. Other refusals keep `{kind, message}`.
- Done 2: the three size refusals (`caiso_body_too_large` in the route and service, `caiso_too_large` for rows and for the zip member) end with "Download a shorter period from OASIS and add it again."
- Done 3: both panels show "Stored as <readable name> (version N)" from a new `label` on the CAISO and day-ahead answers (same label as the series meta); the read-only reason is one line per panel, pinned by a test in each.
- Tests: `test_caiso_oasis.py`, `test_market_prices_routes.py`, `CaisoOasisPrices.test.tsx`, `DayAheadPrices.test.tsx`. No new route, no CAISO request, no CAISO value (LG11-CAISO-CLEAR).

Comments (GK B (107) plan GO, 2026-12-19, conditions met): `columns` only for `caiso_missing_column`, REQUIRED order (literal test); the panel reads `columns` when present, else shows the server message and names no column; `label` comes from the same function as the series meta (equality tests for CaisoOut and DayAheadOut); no chat path reaches these routes (test_route_chat_disposition, test_golden_coverage pass); size next step names no path or limit; mutants (columns set for every kind; label from another source) both killed.
