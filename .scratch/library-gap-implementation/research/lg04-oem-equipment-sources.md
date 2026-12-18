<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# LG-04: sources for model-identified OEM equipment and footprint dimensions

Ticket: [LG-04](../issues/04-oem-equipment-and-footprints.md). Master inspected: `922654ef`, 2026-12-18.
Rules applied: the [research protocol](../research-protocol.md), C4, owner decisions LG01-R1 and LG20-CLEAR, GK A conditions O1-O4.

## Result

No OEM dimension, clearance or model-identified rating is admitted. `campus_assets.yaml` is unchanged. The library has only grid assets (transformers, cables, capacitor banks, shunt reactors, STATCOMs, switchgear) and no dimension field; the footprint seam is #712's user-entered `asset_footprints` (metres), which stays the only footprint source.

## Field/source map

| Field | Candidate | Verdict | Evidence (fetched 2026-12-18) |
|---|---|---|---|
| ESS/battery model, kW, kWh, V | CEC Solar Equipment Lists, Energy Storage System list | NEEDS INFO | `https://www.energy.ca.gov/programs-and-topics/programs/solar-equipment-lists` returned 200 and shows only "Copyright © 2026 State of California"; no data licence text. The list app `https://solarequipment.energy.ca.gov/Home/PropertyDetails/EnergyStorage` returned HTTP 500, so no file, column layout or hash was inspected. Search snippets say entries are manufacturer self-reported and carry no dimensions. No LG-01 register entry. |
| Distribution-transformer efficiency | DOE certification data | NEEDS INFO | `https://www.regulations.doe.gov/certification-data/` returned 403 through this session's proxy; nothing inspected. Efficiency data would not carry dimensions in any case. |
| Body size, installed envelope, service clearance, land | OEM datasheets and installation manuals | NO GO (rights) | Usually all-rights-reserved; no OEM datasheet or licence URL was fetched on 2026-12-18: no template model was selected, so no exact model/revision drawing was named, and no LG-01 clearance covers OEM documents. |
| Body size for all classes | Scaling by MW | NO GO | Dimensions do not scale linearly; LG-04-02 requires a documented count/configuration or refusal. |

## Unavailable fields and safe fallback

Dimensions (body, envelope, clearance, land) are unavailable for every class. Fallback: the user's explicit #712 envelope; shipped placeholder sizes stay labelled as placeholders. No fabricated footprint, no inferred clearance.

## Acceptance tests

`tests/gridspine/test_campus_assets_lg04.py` (characterisation): LG-04-03 (an explicit envelope is stored and returned literally through `site_service`, which has no link to the library) and the absence-of-link part of LG-04-04 (the library schema has no dimension field; the loader refuses an invalid rating by entry and field). These pin that no library path can produce or change a footprint; they do not test a "named reason".
LG-04-01, LG-04-02 and LG-04-05 stay planned, no consumer: no mm converter, count-based sizing or library-to-footprint apply path exists. A model-only record yielding "no footprint plus a named reason" (O3) is likewise planned: the library has no such record type.

## Not delivered

The protocol's bounded fixture/extraction recipe, independent oracle and a named consumer: none exists because no value was admitted. They come with the first cleared source.

## To reopen

A cleared source (owner clearance under LG01-R1/LG20-CLEAR, or an OEM's written permission) with an exact edition, hash and cell for named template models, plus a consumer for an apply path.
