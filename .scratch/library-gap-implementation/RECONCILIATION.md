<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Reconciliation with master, 2026-12-18

The plan was written against master `aba252d2` (2026-10-25) and approved by GK with nine conditions against `7234bfbd` (#713, comment 6423480980, @1d79b630). This page records its state on master `2352fe9195f0130a8c4475f0b3d6da3ffa9e3e98`.

## How it was checked

- Every native path and regression-test anchor that the 19 tickets cite was resolved on `2352fe91`. All of them exist.
- Issue Status lines in `.scratch/money-year`, `.scratch/campus-library-gaps`, `.scratch/gridspine-library-eu`, `.scratch/site-commercial-ux` and `.scratch/dc-template-study-chain`, plus the code each ticket names, were compared with the gap each ticket recorded at aba252d2. `.scratch/gridspine-library-research` (only `terms/`) and `.scratch/site3d-dc-library` (only `shots/`) hold no issue that covers a ticket.
- The merge state of #491, #524, #527, #694, #704, #711, #712, #747, #1173 and #1500 was read from GitHub.
- Master history after 2026-12-15 is squashed in places (many paths appear first in merge 5d7a5cd4, #2762), so PR numbers come from issue Status lines and PR titles rather than commit subjects.

## Per ticket

| Ticket | State | Evidence and gap left | GK conditions |
|---|---|---|---|
| LG-01 | OPEN | No source/field/consumer/rights/status register exists. `.scratch/gridspine-library-eu/source-register.json` is unchanged since aba252d2. Since then: tariff currency stamping landed (gridspine-library-eu 01–05: #1259, #1279, #1290, #1350), packs 2026-10-26 … 2026-12-13 and regional `2026-10-26+{uk,us_federal,ca_federal}` were added, five common PPA/CfD contract items (`common_items/contract/eu-*.json`, illustrative) and an ENTSO-E day-ahead fetch (`pypsa-gui/backend/services/market_prices.py`) shipped. The register maps all of these. | C1, C4, C9 |
| LG-02 | DONE | #747 (merged 2026-10-27, titled "Money-year 01 phase 2 … (LG-02)") built pack 2026-10-26 with uk/us_federal/ca_federal rebuilt on it, moved the template, ammonia, IPP, redundancy and study pins together, stored the HICP conversion for seed tariffs in the manifest, and published a row-level before/after table (every template's objective/NPV/LCOE ratio 1.000000000). `.scratch/money-year/issues/01–03` are done. Not covered: LG-02-05's no-EUR-fallback case for a new regional example; it moves to LG-18 (GK C7). | — |
| LG-03 | OPEN | `SeriesMeta` (`pypsa-gui/backend/services/library/series_store.py`) still carries only source, vintage_year, provider, description, settlement, unit, source_unit, label, notes: no currency, product, interval label or revision, and there is no semantic manifest. Tariffs gained a currency stamp (`JURISDICTION_CURRENCY` in `models/commercial.py`); series did not. | C3, C4, C5, C6, C9 |
| LG-04 | PARTLY | #712 (merged 2026-10-26) shipped optional footprint dimensions: `pypsa-gui/frontend/src/components/AssetFootprintEditor.tsx`, `asset_footprints` in `backend/services/site_service.py`. `.scratch/asset-footprints/implementation.md` says no sourced numeric default shipped. Gap: the model-identified OEM dimension/clearance and CapEx subset. #711 merged as a spec only; no scene-generation runtime exists. | C2, C3, C4, C5, C9 |
| LG-05 | PARTLY | H2 220/110 kV pair closed (#1173, #1500; losses partly cited). Every electrical field in `campus_assets.yaml` is still assumed: transformers (34), cables (12), capacitor banks (9), shunt reactors (9), switchgear (13), STATCOMs (9). The field map is in the ticket; GK A G05-1…4 apply. | C2, C3, C4, C5, C9, G05-1…4 |
| LG-06 | OPEN | The `battery.*` rows in pack 2026-12-13 (including `degradation_calendar`, `degradation_cycling`) are unchanged from 2026-10-25. Pack 2026-10-30 split supercapacitor and high-C battery into MW and MWh parts (AS-02); that is structure, not a sourced lifecycle reference. | C2, C3, C4, C5, C9 |
| LG-07 | OPEN | `electrolysis.investment.*` rows are unchanged; efficiency 0.6217 is still assumed. Fuel cells (SOFC/PEMFC stack rows from DEA via technology-data v0.14.0) were added, not electrolysers. | C2, C3, C4, C5, C9 |
| LG-08 | OPEN | `common_items/tariff/` still holds only the two partial TenneT items; the weighted monthly peak is still "not modelled". Tariff currency stamping (#1259–#1350) is done and is reused, not rebuilt. | C2, C3, C4, C5, C9 |
| LG-09 | OPEN | The eh_site URDB import path exists (offline fixture, `.scratch/study-harness/issues/35`); there is no US tariff library item and no complete US C&I schedule. | C2, C3, C4, C5, C9 |
| LG-10 | OPEN | `TariffPeriod` still uses integer `start_hour`/`end_hour` (`pypsa-gui/backend/models/commercial.py`, near line 240). Conditional: start only if LG-08/09 find a pilot tariff that needs minute bands. | C3, C5, C9 |
| LG-11 | PARTLY | An ENTSO-E day-ahead fetch shipped (`pypsa-gui/backend/services/market_prices.py`, site-commercial-ux 06 S1): user token, per-zone/year cache, series into the Library. It averages PT15M/PT30M to hourly and binds no semantics; its live E2E waits on `ENTSOE_API_TOKEN` (ENTSOE-TOKEN-1). Gap: a US product, preserved source granularity and revision, and the LG-03 binding. Extend `market_prices.py`; do not build a second fetcher. | C2, C3, C4, C5, C9 |
| LG-12 | OPEN | Five common PPA/CfD contract items landed (`common_items/contract/eu-*.json`, SCU 06 S2a), labelled "illustrative, not market data" with EC/Pexapark ranges. No benchmark-edition refresh (e.g. LBNL) exists. Those items are inputs to compare against, not a benchmark. | C2, C3, C4, C9 |
| LG-13 | OPEN | Only adjacent work exists: DC 72 adds user-entered planned-outage windows (`MCInputs.planned_out`, maintenance editor). No service-quality reference and no sourced FOR/MTTR set. | C2, C3, C4, C5, C9, G13-1…6 |
| LG-14 | OPEN | Packs still carry the same two synthetic load profiles (`commercial_office`, `industrial_two_shift`). Expert load-profile editing (DC 06b PR2b) is not a calibrated profile set. | C3, C4, C9 |
| LG-15 | OPEN | grid-to-process 01–29 are done but are template/engine work. New DC cost/architecture rows (`dc-arch-*`, `dc-business-case`) are assumed with ranges. No per-sector field-gap map, no sourced H2/NH3 pilot. | C2, C3, C4, C5, C9 |
| LG-16 | PARTLY | `.scratch/dc-template-study-chain/issues/06` (synthetic sub-second DC load, seeded generator stored as `dc_hires` artefacts) is done; 06c/06e are needs-triage; GC-11 added transient and quasi-steady sub-windows. Gap: an admission gate and adapter for measured event/control evidence. Needs the owner's scope call (RLR-527) before a builder starts. | C4, C5, C9 |
| LG-17 | PARTLY | #2844 added Save to Library for contracts, PPAs and connection agreements (`.scratch/site-commercial-ux/issues/05` L1/L2; `pypsa-gui/backend/services/library/project_copies.py`). SCU 05 L3 (update available) is in flight in a live session. Gap: per-collection Guided/Expert/AI coverage rows for each admitted collection. Start after SCU 05 L3 merges; do not touch its files while it is open. | C3, C9 |
| LG-18 | OPEN | Each regional `values.csv` (`2026-10-26+uk`, `+us_federal`, `+ca_federal`) has the same rows as 10-21/10-22 (uk 9, ca_federal 9, us_federal 6). Also carries LG-02-05. | C2, C3, C4, C5, C7, C9 |
| LG-19 | OPEN | An audit, no code. `.scratch/project-workflow/library-and-live-lookup.md` is a draft; `.scratch/site-commercial-ux/issues/05` L4/L5 own the fetch tool and carry C8 (added by a follow-up docs PR after #2858 merges, because #2858 edits that file now and premerge does not waive `.scratch` overlaps; until then the coordinator carries C8 in any L4/L5 brief). Two shipped network paths are audited against C8: `harness/providers/research.py` (study-harness web_search/web_fetch with per-call caps, no official-host allowlist or org kill switch) and `services/market_prices.py`. | C8, C9 |

Totals: 1 done (LG-02), 5 partly done (LG-04, 05, 11, 16, 17), 13 open. LG-19 is an audit; the fetcher it checks is built in SCU 05 L4/L5.

## Where each GK condition lands

- **C1 Rebaseline**: LG-01. `baseline/` stays as the aba252d2 record, labelled as such.
- **C2 Money year**: `02` added to Blocked by for LG-04, 08, 09, 11, 12, 13 and 15 (LG-06, 07 and 18 already had it). LG-02 is done (#747), so this is satisfied now; the line keeps the rule visible.
- **C3 Pins**: every ticket that can touch a pack, default or tariff schema (03, 04, 05, 06, 07, 08, 09, 10, 11, 12, 13, 14, 15, 17, 18). The wording is GK's narrow form: no repin except through LG-02's change (#747); any later repin is its own GK-reviewed ticket.
- **GK A on #2861**: G05-1…4 in LG-05, G13-1…6 in LG-13 (comment 7831814272).
- **C4 Sources**: every ticket that admits a value.
- **C5 Plan gate**: `Gated: yes` on 03, 04, 05, 06, 07, 08, 09, 10, 11, 13, 15, 16, 18, 19. LG-03 also needs a schema review.
- **C6 Hashing**: LG-03.
- **C7 No EUR fallback**: LG-18, which also carries the test LG-02-05 (not covered by #747); `validation-matrix.md` and `plan.json` file it under LG-18.
- **C8 Live fetch**: SCU 05 L4/L5 build the fetcher and carry C8's items in their issue file (added by a follow-up docs PR after #2858 merges, because #2858 edits that file now and premerge does not waive `.scratch` overlaps; until then the coordinator carries C8 in any L4/L5 brief). LG-19 audits the two shipped network paths and L4's security plan against C8 and files gaps; it builds nothing.
- **C9 Overlap**: all open tickets. The outsourced register on master lists P (five wording fixes), Q (tool-selection pins in `harness/catalogue*`) and S (stale Status lines, pack 2) as briefed and not started, K as taken back (#851 in flight on its branch), and #713 itself. None touches this folder. Q borders LG-17-05; the boundary is written in LG-17. Codex D (read-only reference preview) merged, so its preview rule is master behaviour that LG-17 keeps. Also: SCU 05 L3 is in flight (#2858; LG-17 waits); DC 72 #2853 touches the adequacy MC inputs (LG-13 plans around it).
- **PR-SIZE-1**: LG-03, 04, 10, 12 and 17 name their slices in the ticket; the plan GO confirms them.

## Dropped from #713

- `baseline/library-tests.log` and `baseline/library-tests.xml`: no ticket needs them; they stay on #713's head `1d79b630`.
- `SPEC-VALIDATION.md`: its structural checks were against aba252d2; this page replaces it.
