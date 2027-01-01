# Optional European technology references

`eu-dea-2026-08.json` is an attributed, modified subset of the Danish Energy Agency / Energinet August 2026 electricity/heat and renewable-fuel workbooks. Both inspected workbook `Intro` sheets state **Attribution 4.0 International (CC BY 4.0)**. See the JSON for original URLs, SHA-256, cells, labels, number formats, licence, attribution and modifications. No endorsement is implied.

The existing native `PackValue` and `CostPart` models are returned by `services.library.europe_reference.load_europe_technology_reference(technology, projection_year)`, inside a source/applicability wrapper. `available_europe_technology_references()` lists selectors. Twenty-four explicit technology/year snapshots cover utility onshore wind, fixed-tilt utility PV, commercial/industrial rooftop PV, and 100 MW AEC/PEM electrolysis. No projection interpolation occurs.

These are optional benchmarks. They are not registered as a new automatic defaults-pack version and do not create another database. The reader makes no network calls and writes no project or Library records. UI/chat discovery and approved apply wiring are subsequent work; the references are not yet selectable in the application's UI.

Clearance: the owner cleared the DEA generation and renewable-fuels catalogues for the shared (`common`) library on 2026-10-21, with the in-file CC BY 4.0 governing over the ens.dk site disclaimer. The two August 2026 workbooks are recorded as `DEA-POWER` and `DEA-FUELS` in `.scratch/gridspine-library-research/terms/clearances.json`.

## Reference or default: which is which

| | Defaults pack (`defaults_pack/`, plus #499's regional versions) | This reference (`europe_reference.py`) |
|---|---|---|
| Role | The **seeded default**: what a new study's assumptions ledger starts from | An **explicit, opt-in benchmark** the user looks up and may choose to apply |
| Selected | Automatically: the latest generic (EU) version, or the project's regional version | Only by an explicit technology and projection year |
| Data | technology-data v0.14.0 (DEA), 2020 EUR, projection year 2030; regional packs in their own currency | DEA August 2026 workbooks: wind in 2020 EUR, PV and electrolysis in 2025 EUR, several projection years |
| Writes | Seeds new studies; versions never change once shipped | Nothing: no pack, project or Library row |

Some keys exist in both (`onwind.*`, `solar-utility.*`; the reference AEC stands beside the pack's `electrolysis.*`), and their values differ. They must never silently disagree. `compare_europe_reference_with_pack(reference, pack)` returns each parameter beside the pack value the project would otherwise get, with both sources and both money years, and a `differs` flag. It converts nothing, picks neither side and writes nothing. Any later apply step shows that comparison as its preview and writes only to the asset the user chose.

Each entry also carries typed cost units, the same vocabulary as defaults-pack values:

- `capacity_basis_code`: `output_electric` (wind), `output_electric_ac` (both PV archetypes) or `input_electric` (AEC/PEM; never scaled by efficiency). The shared set also has `output_electric_dc`, `output_product`, `storage_energy` and `not_applicable` for pack rows; this reference ships none of them.
- `includes_grid_connection`: `true` where the source says its investment includes grid connection (wind, utility PV), otherwise `"unknown"`.

Important boundaries:

- Wind is **2020 EUR**; updated PV sheets are **2025 EUR**; the fuel workbook is **2020 EUR, except its electrolysis chapter (the AEC and PEM rows here), which is 2025 EUR**. Projection year is a separate coordinate. No inflation, FX or national calibration is performed.
- Wind/PV are per electrical output capacity; these PV rows use **AC** capacity. Electrolyser costs are per **total electrical input** capacity, efficiencies are **LHV** based.
- Wind/PV FOM share is derived from the exact absolute FOM and investment cells, with the same money/capacity/projection basis. Absolute costs can decline even while their percentage of CapEx rises.
- Total source investment may already include grid connection, land or other site components. Read `included_costs` before combining costs. Wind VOM, electrolyser stack replacement, water/electricity, auxiliary flows and degradation remain separate terms.
- `illustrative=False` denotes a cited source value, not a measured customer fact, country calibration, OEM guarantee or engineering approval. Applicability remains a benchmark.
- SOEC lifetime ambiguity and H2 tank/cavern O&M unit ambiguities are research findings, not guessed numerical imports.

Extraction: `.scratch/gridspine-library-eu/build_dea_reference.py` accepts only the two exact inspected workbook hashes, reads cached values without evaluating formulas/macros/external links, checks selected row/year labels, and produces deterministic bytes. Raw workbooks are not bundled. A different source release requires a new reference version, fresh assessment and hash pin, in a new file. A label in this file that does not match its source is corrected in place (see Corrections): the earlier pin is then listed in `europe_reference._EARLIER_PINS` with what changed, so a cost applied under it reads fresh where its entry is the same and says what was corrected where it is not.

## Electrolyser lifecycle boundary (LG-07)

`eu-dea-2026-08-h2-lifecycle.json` holds the cells of the DEA August 2026 renewable-fuels workbook (same workbook as above, sha256 `07ac3ef1…ffee`, CC BY 4.0, owner clearance DEA-FUELS) that the AEC/PEM rows leave out: stack versus stack+BOP electricity (kWh/kgH2), LHV and HHV efficiency on total electrical input, plant life and stack replacement interval (hours), the stack/BOP/compression share of the investment, degradation, outages, water and the source notes on compression (30 to 80 bar) and stack replacement. Every value keeps its sheet, cell, label, edition and money year (EUR 2025, real). It has its own pin (`_LIFECYCLE_SHA256`); a wrong or missing file refuses only `load_electrolyser_lifecycle_boundary` and `reference_detail` then says so in `lifecycle_unavailable`.

It is **display only**: `reference_detail` adds a separate `lifecycle` key for the two electrolyser references; the pack comparison and every other reference are byte-equal to before. Nothing is applied, repriced or turned into a load. The source gives no stack replacement cost (note P) and no separate compression or cooling electricity; the file says so under `not_stated`, and the stack share is labelled "not a replacement quote". `h2_output_mw_to_input_mw` converts an H2 output MW to electrical input only with an explicit LHV or HHV basis. Extraction: `.scratch/gridspine-library-eu/build_dea_h2_lifecycle.py`.

## Utility-scale Li-ion battery reference (LG-06)

`eu-dea-2026-08-storage-battery.json` holds selected cells of sheet `180 Lithium Ion Battery` of the DEA **Technology Data for Energy Storage** data sheet (version 0011, amended July 2026; sheet 180 amended May 2025), https://ens.dk/media/6589/download, sha256 `227c63de212697978815a0a6ed86d84527899d2ae309fd411a6a8490fe122405`. The Intro sheet states CC BY 4.0; owner clearance `common` (2026-10-21). The `.license` file sits next to the JSON.

- Currency **EUR 2020, real** (source note: 2024 prices deflated by 0.84, ECB HICP). Nothing is inflated, converted or moved to nominal.
- Source years only (2025/30/35/40/50). Any other year is a typed refusal (`year_not_in_source`), never interpolated.
- Cost is published as energy (MEUR/MWh), power (MEUR/MW) and other project cost / EPC (MEUR/MWh) components; the aggregate specific investment is `energy + power·P/E + other` at the source unit's ratio only (3 MWh / 1.5 MW in 2025). `battery_system_cost` sums the components once; `battery_aggregate_investment_eur` refuses any other ratio.
- Fixed O&M includes all replacement and maintenance (note O); asking for replacement parts with it is refused (`replacement_already_in_fom`).
- Cycle life states no DoD, temperature or C-rate (note S): reference only, no degradation law.
- Display only: `reference_detail("li-ion-utility", year)` (and the chat tool `get_library_reference`) returns it in the `battery` key; it is not in `list_references`, has no pack row, and `reference_apply` refuses it (`reference_display_only`). A wrong or missing file makes `battery_unavailable` say so; other references still load.
- Extractor: `python -I .scratch/gridspine-library-eu/build_dea_storage_battery.py STORAGE_XLSX OUTPUT_JSON` (accepts only the sha above; the workbook is not committed). The JSON's own sha256 is pinned in `europe_reference.py` and a test.

## Corrections

- **2026-12-31, electrolysis money year.** The ten AEC and PEM entries of `eu-dea-2026-08.json` and every row of `eu-dea-2026-08-h2-lifecycle.json` were labelled 2020 EUR. The fuels workbook's Intro sheet (rows 6 and 7, same file hash) says: "All cost data is in 2020 EURO. Except the chapters on pyrolysis and electrolysis which are in 2025 EURO". They now state 2025; no price changed, and both file pins moved. A cost applied before this date keeps the 2020 in its own record, so an investment case that converts money years still raises it by five years of escalation; applying the reference again corrects it. Nothing is changed automatically.
