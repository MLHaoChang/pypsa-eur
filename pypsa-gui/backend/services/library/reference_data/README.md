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
| Data | technology-data v0.14.0 (DEA), 2020 EUR, projection year 2030; regional packs in their own currency | DEA August 2026 workbooks: wind and fuels in 2020 EUR, PV in 2025 EUR, several projection years |
| Writes | Seeds new studies; versions never change once shipped | Nothing: no pack, project or Library row |

Some keys exist in both (`onwind.*`, `solar-utility.*`; the reference AEC stands beside the pack's `electrolysis.*`), and their values differ. They must never silently disagree. `compare_europe_reference_with_pack(reference, pack)` returns each parameter beside the pack value the project would otherwise get, with both sources and both money years, and a `differs` flag. It converts nothing, picks neither side and writes nothing. Any later apply step shows that comparison as its preview and writes only to the asset the user chose.

Each entry also carries typed cost units, the same vocabulary as defaults-pack values:

- `capacity_basis_code`: `output_electric` (wind), `output_electric_ac` (both PV archetypes) or `input_electric` (AEC/PEM; never scaled by efficiency). The shared set also has `output_electric_dc`, `output_product`, `storage_energy` and `not_applicable` for pack rows; this reference ships none of them.
- `includes_grid_connection`: `true` where the source says its investment includes grid connection (wind, utility PV), otherwise `"unknown"`.

Important boundaries:

- Wind is **2020 EUR**; updated PV sheets are **2025 EUR**; the fuel workbook is **2020 EUR**. Projection year is a separate coordinate. No inflation, FX or national calibration is performed.
- Wind/PV are per electrical output capacity; these PV rows use **AC** capacity. Electrolyser costs are per **total electrical input** capacity, efficiencies are **LHV** based.
- Wind/PV FOM share is derived from the exact absolute FOM and investment cells, with the same money/capacity/projection basis. Absolute costs can decline even while their percentage of CapEx rises.
- Total source investment may already include grid connection, land or other site components. Read `included_costs` before combining costs. Wind VOM, electrolyser stack replacement, water/electricity, auxiliary flows and degradation remain separate terms.
- `illustrative=False` denotes a cited source value, not a measured customer fact, country calibration, OEM guarantee or engineering approval. Applicability remains a benchmark.
- SOEC lifetime ambiguity and H2 tank/cavern O&M unit ambiguities are research findings, not guessed numerical imports.

Extraction: `.scratch/gridspine-library-eu/build_dea_reference.py` accepts only the two exact inspected workbook hashes, reads cached values without evaluating formulas/macros/external links, checks selected row/year labels, and produces deterministic bytes. Raw workbooks are not bundled. A different source release requires a new reference version, fresh assessment and hash pin; do not overwrite this shipped version.

## Electrolyser lifecycle boundary (LG-07)

`eu-dea-2026-08-h2-lifecycle.json` holds the cells of the DEA August 2026 renewable-fuels workbook (same workbook as above, sha256 `07ac3ef1…ffee`, CC BY 4.0, owner clearance DEA-FUELS) that the AEC/PEM rows leave out: stack versus stack+BOP electricity (kWh/kgH2), LHV and HHV efficiency on total electrical input, plant life and stack replacement interval (hours), the stack/BOP/compression share of the investment, degradation, outages, water and the source notes on compression (30 to 80 bar) and stack replacement. Every value keeps its sheet, cell, label, edition and money year (EUR 2020, real). It has its own pin (`_LIFECYCLE_SHA256`); a wrong or missing file refuses only `load_electrolyser_lifecycle_boundary` and `reference_detail` then says so in `lifecycle_unavailable`.

It is **display only**: `reference_detail` adds a separate `lifecycle` key for the two electrolyser references; the pack comparison and every other reference are byte-equal to before. Nothing is applied, repriced or turned into a load. The source gives no stack replacement cost (note P) and no separate compression or cooling electricity; the file says so under `not_stated`, and the stack share is labelled "not a replacement quote". `h2_output_mw_to_input_mw` converts an H2 output MW to electrical input only with an explicit LHV or HHV basis. Extraction: `.scratch/gridspine-library-eu/build_dea_h2_lifecycle.py`.
