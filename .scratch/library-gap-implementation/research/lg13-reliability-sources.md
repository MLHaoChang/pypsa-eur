<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# LG-13: supply-quality references versus component outage and maintenance data

Ticket: [LG-13](../issues/13-reliability-and-maintenance-evidence.md). Master inspected: `c762ac51`, 2026-12-18.
Rules applied: the [research protocol](../research-protocol.md), C2-C5, C9, G13-1 to G13-6, owner decisions LG01-R1 and LG20-CLEAR.

## Result

- **Service quality (map A): GO on rights, NEEDS INFO on edition status, no consumer.** EIA-861 2025 state totals (TX, VA, OR) are recorded below with hashes, sheet, rows and hand-transcribed cells, so the first consumer can admit them without re-research. No value ships: no native module reads a service index today, and a reference without a named consumer stays research-only (protocol; GK A (61) plan verdict, option (b)). The reference file and its refusal function come with that consumer through a scope amendment.
- **Component forced outage and repair (map B): NO GO.** No source with usable rights and FOR (forced hours / (service + forced hours)) semantics was found. `CARRIER_DEFAULTS` in `services/adequacy/occurrence.py` keeps its values and citation text and stays labelled approximate (G13-5).
- **Maintenance (planned outages): no source.** DC 72's user-entered `MCInputs.planned_out` windows remain the only maintenance model (G13-2). Per-asset evidence a user holds stays in the project's `asset_health.json`, which never sets a rate.

## Map A: service indexes, for supply screening only

| Field | EIA-861 `Reliability_2025.xlsx`, sheet `State Totals` | Semantics kept |
|---|---|---|
| Identity | Data Year (col A), State (col B) | Two-letter state; data year 2025 |
| Cohort / exposure | Number of Customers (col C IEEE, col M any standard) | Customers of the utilities that reported under that standard; not every customer in the state |
| SAIDI, SAIFI, CAIDI with MED | cols D, E, F (IEEE); N, O, P (any) | IEEE 1366, all events incl. Major Event Days; minutes/yr, interruptions/yr, minutes/interruption |
| without MED | cols G, H, I (IEEE); Q, R, S (any) | IEEE 1366 MED excluded |
| loss of supply removed, with MED | cols J, K, L (IEEE only) | Interruptions caused by loss of supply (transmission/generation) removed |
| Not in the source | momentary interruptions per state, voltage level, weather, age, planned/forced split, repair clock, aggregation weights | Unknown; never filled in |

"Any standard" equals IEEE plus utilities reporting under another standard (sheet footnote, row 55), so the two blocks are different cohorts and are not mixed. The state aggregation method (customer weighting) is not stated in the sheet: the rows are shown as published, never re-aggregated.

**Why these are not an outage rate (LG-13-01).** SAIDI and SAIFI average sustained interruptions over a utility's distribution customers. They mix network locations, voltages and causes; they carry no unit's service hours, and CAIDI is a customer-weighted restoration time, not a repair-time distribution of one component. A UPS, a genset or a site's own grid connection needs a forced-hours ratio and a repair clock for that asset. The first consumer must refuse that conversion for every target and name why; until then nothing reads these figures.

## Map B: asset failure and repair, for native outage models

| Native field | Needs | Candidate | Verdict |
|---|---|---|---|
| `outage_rate_value` with basis FOR | forced hours / (service + forced hours) of a cohort, report year, averaging window, unit size class (G13-1, G13-6) | NERC GADS (data, GAR, State of Reliability) | NO GO for admission: GADS unit data is restricted to reporting entities and subscribers; public NERC reports are NERC copyright with no reuse grant on record and no LG-01 register entry. Not fetched this session. |
| same | same | OREDA | NO GO: register `research_only`, `restricted_or_subscription`. |
| same | same | IEEE 493 (Gold Book) tables | NO GO: IEEE copyright, no clearance. |
| `mttr_hours` | mean or median repair time stated, repair clock start/stop, exponential-repair assumption disclosed (G13-6) | none of the above publishes a usable public repair distribution | NO GO |
| battery / BESS forced rate | cohort, exposure, event definition | public BESS failure incident lists count events with no exposure denominator | NO GO (allowed by the ticket: sparse public BESS evidence) |
| maintenance events | planned schedule per asset | customer/OEM records only with explicit org permission | Not admitted; stays in the user's project (`asset_health.json`) |

Rules any later admission must meet, from G13-1 to G13-4: EFORd, EAF, EUOF or any metric including planned or maintenance outage is never used as FOR; a planned-inclusive rate is never applied next to `planned_out` windows; a rate that includes common-mode events is split once with the β split or refused; overrides credit units at the capacity the engines use.

## Existing defaults (G13-6): NEEDS INFO

`CARRIER_DEFAULTS` cites "≈ NERC GADS 2019-2023 … class average (EFORd)" without the report year, size class or a row per class. The values are not changed and not re-cited here (G13-5: a new default is a new versioned default). To close: a public NERC report with a reuse grant, its year, window and size class per row; then a new versioned default with saved projects keeping theirs.

## Reconciliation item, out of scope

`pypsa-gui/backend/project_templates/eh_templates.py` derives the data-centre templates' `grid_supply` FOR and MTTR from a CEER-ECRB TSO SAIDI/SAIFI pair (DC01-OUTAGE-1, labelled `assumed`, formula shown). The ticket's step 3 says no rate is derived merely from SAIDI/SAIFI. The templates are pinned (C3), so nothing changes here; it is the owner's and GK's call whether a later ticket replaces it.

## Resource and rights record (map A)

| Item | Value |
|---|---|
| Source id | `rel-eia861` (owner clearance `common`, 2026-10-21, `terms/rel-eia861.md`): US government work, public domain; acknowledge source and date |
| Resource | `https://www.eia.gov/electricity/data/eia861/zip/f8612025.zip`, HTTP 200, 4,756,816 bytes, sha256 `f59f6c732bf685fe0a1591b32227f5ce572dc0dfd26bb5caaeed128ac4e3a396`, fetched 2026-12-18 |
| Member | `Reliability_2025.xlsx`, 204,957 bytes, zip timestamp 2026-10-07, sha256 `44384751553f4d6b17723331a8e68b03c166ad2e7a81b97659ae08d79fe91e45` |
| Edition | NEEDS INFO. The in-zip "Whats New 2025 861WebFiles.docx" reads "October 7, 2026 Final 2025 Annual Electric Sales and Revenue Data", but the landing page `https://www.eia.gov/electricity/data/eia861/` returned 503 this session, so final-versus-early-release status is not confirmed from the publisher page. Re-check before admission. |
| Attribution | "Source: U.S. Energy Information Administration, Form EIA-861 detailed data, 2025 (released October 7, 2026)." |
| Scope | Rights: common (cleared). Use: research-only until a consumer exists. `automatic_import_approved=false`. No money value (C2 not applicable). |

OEB distributor scorecards (`rel-oeb-scorecard`, cleared common with the OGL-Ontario line) and Enedis (user-scoped only) were not fetched; they stay as their terms records describe.

## Extraction recipe

1. Download the zip above into an empty directory; check both sha256 values.
2. Read `Reliability_2025.xlsx` with openpyxl `read_only=True, data_only=True` (cached values; no macros or links executed).
3. Sheet `State Totals`, rows 41 (OR), 47 (TX), 49 (VA); columns A-S as in map A. Copy the values exactly as stored; no rounding or unit change.

## Independent oracle

Hand-transcribed cells (below) are the expected values. A second check from source facts: the sheet's footnote defines CAIDI = SAIDI / SAIFI, so each block's CAIDI must equal SAIDI / SAIFI within the stored precision (SAIDI and CAIDI to 0.1 min, SAIFI to 0.001: tolerance 0.05 min plus the SAIFI rounding propagated, 0.6 min at most here).

| Row | State | IEEE customers | IEEE with MED SAIDI / SAIFI / CAIDI | IEEE without MED | IEEE LOS removed | Any customers | Any with MED | Any without MED |
|---|---|---|---|---|---|---|---|---|
| 41 | OR | 1,246,335 | 259.4 / 0.909 / 285.3 | 97.9 / 0.591 / 165.8 | 238.8 / 0.762 / 313.3 | 1,363,788 | 255.7 / 0.93 / 275 | 103.1 / 0.606 / 170.1 |
| 47 | TX | 8,731,436 | 222.2 / 1.784 / 124.6 | 158.4 / 1.553 / 102 | 204 / 1.661 / 122.8 | 13,600,080 | 224.6 / 1.707 / 131.6 | 130 / 1.287 / 101 |
| 49 | VA | 1,087,610 | 875.6 / 2.584 / 338.9 | 283.7 / 1.877 / 151.1 | 845 / 2.244 / 376.6 | 3,829,887 | 462.3 / 1.996 / 231.5 | 183.3 / 1.48 / 123.9 |

## Existing defaults, per row (G13-6, L7)

| Carrier | Rate / basis / MTTR h | Citation as shipped | Verdict |
|---|---|---|---|
| gas | 0.05 / EFORd / 50 | ≈ NERC GADS 2019–2023 gas CT/CC fleet class average | NEEDS INFO: report year, size class, mean or median MTTR |
| ccgt | 0.04 / EFORd / 50 | ≈ NERC GADS 2019–2023 combined-cycle | NEEDS INFO: same |
| ocgt | 0.06 / EFORd / 40 | ≈ NERC GADS 2019–2023 simple-cycle CT | NEEDS INFO: same |
| coal | 0.07 / EFORd / 60 | ≈ NERC GADS 2019–2023 coal | NEEDS INFO: same |
| lignite | 0.07 / EFORd / 60 | ≈ coal class applied to lignite | NEEDS INFO: no lignite cohort |
| nuclear | 0.02 / EFORd / 150 | ≈ NERC GADS 2019–2023 nuclear | NEEDS INFO: same |
| oil | 0.08 / EFORd / 50 | ≈ NERC GADS 2019–2023 oil/petroleum | NEEDS INFO: same |
| biomass | 0.06 / EFORd / 60 | ≈ ENTSO-E ERAA biomass class | NEEDS INFO: ERAA edition and table |
| hydro | 0.02 / EFORd / 40 | ≈ NERC GADS 2019–2023 conventional hydro | NEEDS INFO: same |
| battery | 0.02 / FOR / 24 | ≈ utility-scale BESS availability surveys | NEEDS INFO: no named survey; sparse public data |

All MTTRs feed an exponential repair model (two-state Markov unit); no source states whether they are means or medians. Values, text and the dict are pinned byte-equal by `test_lg13_shipped_defaults_are_byte_equal`.

## Acceptance tests

`pypsa-gui/backend/tests/test_adequacy_lg13_reliability_evidence.py`, through native consumers only (GK A (61) L1). LG-13-01's EIA load, refusal and CAIDI-oracle parts stay planned, no consumer. Results are in the ticket's delivery record.

## Follow-ups

- [LG-13a](../issues/13a-grid-supply-rate-from-service-index.md): templates' grid-supply FOR/MTTR from CEER SAIDI/SAIFI.
- [LG-13b](../issues/13b-imported-planned-basis-refusal.md): an imported basis such as "EAF" is assumed FOR instead of refused.
