<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Rights review: PyPSA technology-data v0.14.0 rows in the defaults pack (LG-20, LG01-R1)

Date checked: 2026-12-18. Pack version reviewed: `2026-12-13` (latest). Older pack versions add no further technology-data rows (107 keys in every version that has them). No value, pack file or code changed. This is a research record, not a clearance; the owner records the clearance.

Scope: the 107 rows in `pypsa-gui/backend/services/library/defaults_pack/versions/2026-12-13/values.csv` whose `source_url` points at PyPSA/technology-data v0.14.0, or whose source or note names it. None is flagged illustrative at row level except the four SOFC/PEMFC stack and BOP `overnight` rows (`illustrative=true`). The other 309 rows of that file (campus assets, Ei, DEA Transport read directly from ens.dk, PNNL-28866, data-centre and finance defaults) are not technology-data rows and are out of scope.

## Findings

1. **Repository licence.** technology-data's README (v0.14.0): "The code in `scripts/` is released as free software under the GPLv3 ... However, different licenses and terms of use may apply to the various input data." `LICENSE.txt` is GPL-3.0. So GPL covers the scripts, not the data (E8).
2. **The repository's own licence table is empty.** `docs/data.csv` ("The data licences and sources are given in the following table") has a `licence` column that is blank for every source, including the DEA catalogues (E9).
3. **DEA workbooks.** Two of the four DEA workbooks the rows come from state a licence inside the file: the energy-storage catalogue and the renewable-fuels data sheets each contain "License: This work is licensed under Attribution 4.0 International" (CC BY 4.0; E2, E3). The electricity/district-heating and industrial-process-heat workbooks contain no licence, copyright or reuse line (E1).
4. **ens.dk pages.** The DEA catalogue pages state no licence, reuse or citation terms and the site has no copyright or terms-of-use page. They say only that the values are "general representative techno-economic values" that "should not be the basis for final specific investment decisions". Contact for reuse questions: Teknologikatalog@ens.dk (E1).
5. **Third-party figures passed through.** `electrolysis.investment.overnight` (private communications; IEA) and the `nh3-tank` rows (Morgan 2013; a technology-data guesstimate) could not be checked at their publishers: iea.org and UMass ScholarWorks returned HTTP 403 to this session. They stay "unclear".
6. **Attribution.** CC BY 4.0 requires credit, a licence link and a change notice. The pack applies unit and currency-year steps to these values, so a change notice is due. Attribution must name DEA and technology-data v0.14.0. The pack's `source` and `source_url` columns already carry both; this review checked no UI surface that shows them.

## Totals

| Redistribution | Rows |
|---|---|
| yes, with attribution (CC BY 4.0 stated in the DEA workbook) | 25 |
| unclear (no licence stated, or third-party source not verified) | 79 |
| n/a (pack-authored placeholder, no upstream value) | 3 |

## Evidence

All fetched or read on 2026-12-18.

| Id | Evidence |
|---|---|
| E1 | DEA catalogue pages and index: https://ens.dk/en/analyses-and-statistics/technology-catalogues, .../technology-data-generation-electricity-and-district-heating, .../technology-data-industrial-process-heat, .../technology-data-energy-storage, .../technology-data-renewable-fuels (no licence text found; `https://ens.dk/en/copyright` returns 404). Workbook strings read from `inputs/technology_data_for_el_and_dh.xlsx` and `inputs/technology_data_for_industrial_process_heat.xlsx` at tag v0.14.0 (commit efb1c45dee0b26e402fec66ce209c89474bc2d1f): no licence line |
| E2 | `inputs/technology_data_catalogue_for_energy_storage.xlsx` at https://github.com/PyPSA/technology-data/tree/v0.14.0: "License: This work is licensed under Attribution 4.0 International" |
| E3 | `inputs/data_sheets_for_renewable_fuels.xlsx`, same tag: same sentence |
| E4 | Pack row notes (`fom_booked_on_power_part`, `not_used_in_mvp1`) |
| E5 | https://iea.blob.core.windows.net/assets/9e0c82d4-06d2-496b-9542-f184ba803645/TheRoleofE-fuelsinDecarbonisingTransport.pdf (cited by technology-data; licence line not read); https://www.iea.org/terms returned 403 |
| E6 | technology-data `outputs/costs_2030.csv` v0.14.0: "Guesstimate, based on H2 (l) storage tank." |
| E7 | https://doi.org/10.7275/11KT-3F59 redirects to UMass ScholarWorks, which returned 403 |
| E8 | https://github.com/PyPSA/technology-data/blob/v0.14.0/README.md ("Licence") and `LICENSE.txt` |
| E9 | https://github.com/PyPSA/technology-data/blob/v0.14.0/docs/data.csv (and `docs/structure.rst`, "The data licences and sources are given in the following table") |

Not checked: the licence pages inside the DEA PDF reports (only the workbooks were read), the CC BY 4.0 legal text, and any change DEA made to its terms after the v0.14.0 workbooks were produced.

## Review table

Columns: row key; upstream source as technology-data cites it; licence or terms found; redistribution allowed; evidence; illustrative flag in the pack.

| Row | Upstream source | Terms | Redistribution | Evidence | Illustrative |
|---|---|---|---|---|---|
| `battery.power.overnight` | DEA Technology Catalogue for Energy Storage (technology_data_catalogue_for_energy_storage.xlsx) | Workbook states "This work is licensed under Attribution 4.0 International" (CC BY 4.0) | yes, with attribution | E2 | no |
| `battery.power.fom_share` | DEA Technology Catalogue for Energy Storage (technology_data_catalogue_for_energy_storage.xlsx) | Workbook states "This work is licensed under Attribution 4.0 International" (CC BY 4.0) | yes, with attribution | E2 | no |
| `battery.power.efficiency` | DEA Technology Catalogue for Energy Storage (technology_data_catalogue_for_energy_storage.xlsx) | Workbook states "This work is licensed under Attribution 4.0 International" (CC BY 4.0) | yes, with attribution | E2 | no |
| `battery.power.lifetime` | DEA Technology Catalogue for Energy Storage (technology_data_catalogue_for_energy_storage.xlsx) | Workbook states "This work is licensed under Attribution 4.0 International" (CC BY 4.0) | yes, with attribution | E2 | no |
| `battery.energy.overnight` | DEA Technology Catalogue for Energy Storage (technology_data_catalogue_for_energy_storage.xlsx) | Workbook states "This work is licensed under Attribution 4.0 International" (CC BY 4.0) | yes, with attribution | E2 | no |
| `battery.energy.lifetime` | DEA Technology Catalogue for Energy Storage (technology_data_catalogue_for_energy_storage.xlsx) | Workbook states "This work is licensed under Attribution 4.0 International" (CC BY 4.0) | yes, with attribution | E2 | no |
| `battery.energy.fom_share` | none: the pack states no upstream figure (technology-data books no battery-storage FOM; degradation is a placeholder) | Pack-authored; no third-party source | n/a (no upstream value) | E4 | no |
| `battery.energy.degradation_calendar` | none: the pack states no upstream figure (technology-data books no battery-storage FOM; degradation is a placeholder) | Pack-authored; no third-party source | n/a (no upstream value) | E4 | no |
| `battery.energy.degradation_cycling` | none: the pack states no upstream figure (technology-data books no battery-storage FOM; degradation is a placeholder) | Pack-authored; no third-party source | n/a (no upstream value) | E4 | no |
| `solar-utility.investment.overnight` | DEA Technology Data for Generation of Electricity and District Heating (technology_data_for_el_and_dh.xlsx) | Workbook carries no licence line; ens.dk pages state no reuse terms | unclear | E1 | no |
| `solar-utility.investment.fom_share` | DEA Technology Data for Generation of Electricity and District Heating (technology_data_for_el_and_dh.xlsx) | Workbook carries no licence line; ens.dk pages state no reuse terms | unclear | E1 | no |
| `solar-utility.investment.lifetime` | DEA Technology Data for Generation of Electricity and District Heating (technology_data_for_el_and_dh.xlsx) | Workbook carries no licence line; ens.dk pages state no reuse terms | unclear | E1 | no |
| `solar-rooftop.investment.overnight` | technology-data calculation: 50 % DEA 'Rooftop PV commercial', 50 % 'residential' (el_and_dh workbook) | Same as the DEA el_and_dh workbook: no licence line | unclear | E1 | no |
| `solar-rooftop.investment.fom_share` | technology-data calculation: 50 % DEA 'Rooftop PV commercial', 50 % 'residential' (el_and_dh workbook) | Same as the DEA el_and_dh workbook: no licence line | unclear | E1 | no |
| `solar-rooftop.investment.lifetime` | technology-data calculation: 50 % DEA 'Rooftop PV commercial', 50 % 'residential' (el_and_dh workbook) | Same as the DEA el_and_dh workbook: no licence line | unclear | E1 | no |
| `gas-genset.investment.overnight` | DEA Technology Data for Generation of Electricity and District Heating (technology_data_for_el_and_dh.xlsx) | Workbook carries no licence line; ens.dk pages state no reuse terms | unclear | E1 | no |
| `gas-genset.investment.fom_share` | DEA Technology Data for Generation of Electricity and District Heating (technology_data_for_el_and_dh.xlsx) | Workbook carries no licence line; ens.dk pages state no reuse terms | unclear | E1 | no |
| `gas-genset.investment.lifetime` | DEA Technology Data for Generation of Electricity and District Heating (technology_data_for_el_and_dh.xlsx) | Workbook carries no licence line; ens.dk pages state no reuse terms | unclear | E1 | no |
| `gas-genset.investment.efficiency` | DEA Technology Data for Generation of Electricity and District Heating (technology_data_for_el_and_dh.xlsx) | Workbook carries no licence line; ens.dk pages state no reuse terms | unclear | E1 | no |
| `diesel-genset.investment.overnight` | DEA Technology Data for Generation of Electricity and District Heating (technology_data_for_el_and_dh.xlsx) | Workbook carries no licence line; ens.dk pages state no reuse terms | unclear | E1 | no |
| `diesel-genset.investment.fom_share` | DEA Technology Data for Generation of Electricity and District Heating (technology_data_for_el_and_dh.xlsx) | Workbook carries no licence line; ens.dk pages state no reuse terms | unclear | E1 | no |
| `diesel-genset.investment.lifetime` | DEA Technology Data for Generation of Electricity and District Heating (technology_data_for_el_and_dh.xlsx) | Workbook carries no licence line; ens.dk pages state no reuse terms | unclear | E1 | no |
| `diesel-genset.investment.efficiency` | DEA Technology Data for Generation of Electricity and District Heating (technology_data_for_el_and_dh.xlsx) | Workbook carries no licence line; ens.dk pages state no reuse terms | unclear | E1 | no |
| `onwind.investment.overnight` | DEA Technology Data for Generation of Electricity and District Heating (technology_data_for_el_and_dh.xlsx) | Workbook carries no licence line; ens.dk pages state no reuse terms | unclear | E1 | no |
| `onwind.investment.fom_share` | DEA Technology Data for Generation of Electricity and District Heating (technology_data_for_el_and_dh.xlsx) | Workbook carries no licence line; ens.dk pages state no reuse terms | unclear | E1 | no |
| `onwind.investment.lifetime` | DEA Technology Data for Generation of Electricity and District Heating (technology_data_for_el_and_dh.xlsx) | Workbook carries no licence line; ens.dk pages state no reuse terms | unclear | E1 | no |
| `fuel-cell.investment.overnight` | DEA Technology Data for Generation of Electricity and District Heating (technology_data_for_el_and_dh.xlsx) | Workbook carries no licence line; ens.dk pages state no reuse terms | unclear | E1 | no |
| `fuel-cell.investment.fom_share` | DEA Technology Data for Generation of Electricity and District Heating (technology_data_for_el_and_dh.xlsx) | Workbook carries no licence line; ens.dk pages state no reuse terms | unclear | E1 | no |
| `fuel-cell.investment.lifetime` | DEA Technology Data for Generation of Electricity and District Heating (technology_data_for_el_and_dh.xlsx) | Workbook carries no licence line; ens.dk pages state no reuse terms | unclear | E1 | no |
| `fuel-cell.investment.efficiency` | DEA Technology Data for Generation of Electricity and District Heating (technology_data_for_el_and_dh.xlsx) | Workbook carries no licence line; ens.dk pages state no reuse terms | unclear | E1 | no |
| `electrolysis.investment.overnight` | technology-data cites "private communications; IEA", The Role of E-fuels in Decarbonising Transport (2020) | Private communication: no public terms. IEA report terms not verified (iea.org returned 403) | unclear | E5 | no |
| `electrolysis.investment.fom_share` | DEA Data sheets for Renewable Fuels (data_sheets_for_renewable_fuels.xlsx) | Workbook states "This work is licensed under Attribution 4.0 International" (CC BY 4.0) | yes, with attribution | E3 | no |
| `electrolysis.investment.lifetime` | DEA Data sheets for Renewable Fuels (data_sheets_for_renewable_fuels.xlsx) | Workbook states "This work is licensed under Attribution 4.0 International" (CC BY 4.0) | yes, with attribution | E3 | no |
| `electrolysis.investment.efficiency` | DEA Data sheets for Renewable Fuels (data_sheets_for_renewable_fuels.xlsx) | Workbook states "This work is licensed under Attribution 4.0 International" (CC BY 4.0) | yes, with attribution | E3 | no |
| `haber-bosch.investment.overnight` | DEA Data sheets for Renewable Fuels (data_sheets_for_renewable_fuels.xlsx) | Workbook states "This work is licensed under Attribution 4.0 International" (CC BY 4.0) | yes, with attribution | E3 | no |
| `haber-bosch.investment.fom_share` | DEA Data sheets for Renewable Fuels (data_sheets_for_renewable_fuels.xlsx) | Workbook states "This work is licensed under Attribution 4.0 International" (CC BY 4.0) | yes, with attribution | E3 | no |
| `haber-bosch.investment.lifetime` | DEA Data sheets for Renewable Fuels (data_sheets_for_renewable_fuels.xlsx) | Workbook states "This work is licensed under Attribution 4.0 International" (CC BY 4.0) | yes, with attribution | E3 | no |
| `nh3-tank.investment.overnight` | Morgan E. (2013), doi:10.7275/11KT-3F59 (UMass Amherst dissertation) | Rights statement not verified (ScholarWorks returned 403) | unclear | E7 | no |
| `nh3-tank.investment.fom_share` | technology-data contributors' own guesstimate, based on the H2 (l) tank | technology-data repository: GPL-3.0-only covers scripts; the README says other terms may apply to data | unclear | E6 | no |
| `nh3-tank.investment.lifetime` | Morgan E. (2013), doi:10.7275/11KT-3F59 (UMass Amherst dissertation) | Rights statement not verified (ScholarWorks returned 403) | unclear | E7 | no |
| `h2-tank.investment.overnight` | DEA Technology Catalogue for Energy Storage (technology_data_catalogue_for_energy_storage.xlsx) | Workbook states "This work is licensed under Attribution 4.0 International" (CC BY 4.0) | yes, with attribution | E2 | no |
| `h2-tank.investment.fom_share` | DEA Technology Catalogue for Energy Storage (technology_data_catalogue_for_energy_storage.xlsx) | Workbook states "This work is licensed under Attribution 4.0 International" (CC BY 4.0) | yes, with attribution | E2 | no |
| `h2-tank.investment.lifetime` | DEA Technology Catalogue for Energy Storage (technology_data_catalogue_for_energy_storage.xlsx) | Workbook states "This work is licensed under Attribution 4.0 International" (CC BY 4.0) | yes, with attribution | E2 | no |
| `electric-boiler-steam.investment.overnight` | DEA Technology Data for Industrial Process Heat (technology_data_for_industrial_process_heat.xlsx) | Workbook carries no licence line; ens.dk pages state no reuse terms | unclear | E1 | no |
| `electric-boiler-steam.investment.fom_share` | DEA Technology Data for Industrial Process Heat (technology_data_for_industrial_process_heat.xlsx) | Workbook carries no licence line; ens.dk pages state no reuse terms | unclear | E1 | no |
| `electric-boiler-steam.investment.lifetime` | DEA Technology Data for Industrial Process Heat (technology_data_for_industrial_process_heat.xlsx) | Workbook carries no licence line; ens.dk pages state no reuse terms | unclear | E1 | no |
| `electric-boiler-steam.investment.efficiency` | DEA Technology Data for Industrial Process Heat (technology_data_for_industrial_process_heat.xlsx) | Workbook carries no licence line; ens.dk pages state no reuse terms | unclear | E1 | no |
| `electric-boiler-steam.investment.min_load` | DEA Technology Data for Industrial Process Heat (technology_data_for_industrial_process_heat.xlsx) | Workbook carries no licence line; ens.dk pages state no reuse terms | unclear | E1 | no |
| `industrial-heat-pump-ht.investment.overnight` | DEA Technology Data for Industrial Process Heat (technology_data_for_industrial_process_heat.xlsx) | Workbook carries no licence line; ens.dk pages state no reuse terms | unclear | E1 | no |
| `industrial-heat-pump-ht.investment.fom_share` | DEA Technology Data for Industrial Process Heat (technology_data_for_industrial_process_heat.xlsx) | Workbook carries no licence line; ens.dk pages state no reuse terms | unclear | E1 | no |
| `industrial-heat-pump-ht.investment.lifetime` | DEA Technology Data for Industrial Process Heat (technology_data_for_industrial_process_heat.xlsx) | Workbook carries no licence line; ens.dk pages state no reuse terms | unclear | E1 | no |
| `industrial-heat-pump-ht.investment.efficiency` | DEA Technology Data for Industrial Process Heat (technology_data_for_industrial_process_heat.xlsx) | Workbook carries no licence line; ens.dk pages state no reuse terms | unclear | E1 | no |
| `industrial-heat-pump-ht.investment.min_load` | DEA Technology Data for Industrial Process Heat (technology_data_for_industrial_process_heat.xlsx) | Workbook carries no licence line; ens.dk pages state no reuse terms | unclear | E1 | no |
| `industrial-heat-pump-ht.investment.max_sink_temperature` | DEA Technology Data for Industrial Process Heat (technology_data_for_industrial_process_heat.xlsx) | Workbook carries no licence line; ens.dk pages state no reuse terms | unclear | E1 | no |
| `electric-process-heater.investment.overnight` | DEA Technology Data for Industrial Process Heat (technology_data_for_industrial_process_heat.xlsx) | Workbook carries no licence line; ens.dk pages state no reuse terms | unclear | E1 | no |
| `electric-process-heater.investment.fom_share` | DEA Technology Data for Industrial Process Heat (technology_data_for_industrial_process_heat.xlsx) | Workbook carries no licence line; ens.dk pages state no reuse terms | unclear | E1 | no |
| `electric-process-heater.investment.lifetime` | DEA Technology Data for Industrial Process Heat (technology_data_for_industrial_process_heat.xlsx) | Workbook carries no licence line; ens.dk pages state no reuse terms | unclear | E1 | no |
| `electric-process-heater.investment.efficiency` | DEA Technology Data for Industrial Process Heat (technology_data_for_industrial_process_heat.xlsx) | Workbook carries no licence line; ens.dk pages state no reuse terms | unclear | E1 | no |
| `electric-process-heater.investment.min_load` | DEA Technology Data for Industrial Process Heat (technology_data_for_industrial_process_heat.xlsx) | Workbook carries no licence line; ens.dk pages state no reuse terms | unclear | E1 | no |
| `thermal-storage-molten-salt.investment.overnight` | DEA Technology Catalogue for Energy Storage (technology_data_catalogue_for_energy_storage.xlsx) | Workbook states "This work is licensed under Attribution 4.0 International" (CC BY 4.0) | yes, with attribution | E2 | no |
| `thermal-storage-molten-salt.investment.fom_share` | DEA Technology Catalogue for Energy Storage (technology_data_catalogue_for_energy_storage.xlsx) | Workbook states "This work is licensed under Attribution 4.0 International" (CC BY 4.0) | yes, with attribution | E2 | no |
| `thermal-storage-molten-salt.investment.lifetime` | DEA Technology Catalogue for Energy Storage (technology_data_catalogue_for_energy_storage.xlsx) | Workbook states "This work is licensed under Attribution 4.0 International" (CC BY 4.0) | yes, with attribution | E2 | no |
| `thermal-storage-molten-salt.investment.efficiency` | DEA Technology Catalogue for Energy Storage (technology_data_catalogue_for_energy_storage.xlsx) | Workbook states "This work is licensed under Attribution 4.0 International" (CC BY 4.0) | yes, with attribution | E2 | no |
| `thermal-storage-molten-salt.investment.steam_temperature` | DEA Technology Catalogue for Energy Storage (technology_data_catalogue_for_energy_storage.xlsx) | Workbook states "This work is licensed under Attribution 4.0 International" (CC BY 4.0) | yes, with attribution | E2 | no |
| `high-c-battery.power.overnight` | DEA Technology Catalogue for Energy Storage (technology_data_catalogue_for_energy_storage.xlsx) | Workbook states "This work is licensed under Attribution 4.0 International" (CC BY 4.0) | yes, with attribution | E2 | no |
| `high-c-battery.power.fom_share` | DEA Technology Catalogue for Energy Storage (technology_data_catalogue_for_energy_storage.xlsx) | Workbook states "This work is licensed under Attribution 4.0 International" (CC BY 4.0) | yes, with attribution | E2 | no |
| `high-c-battery.power.efficiency` | DEA Technology Catalogue for Energy Storage (technology_data_catalogue_for_energy_storage.xlsx) | Workbook states "This work is licensed under Attribution 4.0 International" (CC BY 4.0) | yes, with attribution | E2 | no |
| `high-c-battery.power.lifetime` | DEA Technology Catalogue for Energy Storage (technology_data_catalogue_for_energy_storage.xlsx) | Workbook states "This work is licensed under Attribution 4.0 International" (CC BY 4.0) | yes, with attribution | E2 | no |
| `high-c-battery.energy.lifetime` | DEA Technology Catalogue for Energy Storage (technology_data_catalogue_for_energy_storage.xlsx) | Workbook states "This work is licensed under Attribution 4.0 International" (CC BY 4.0) | yes, with attribution | E2 | no |
| `ccgt.investment.overnight` | DEA Technology Data for Generation of Electricity and District Heating (technology_data_for_el_and_dh.xlsx) | Workbook carries no licence line; ens.dk pages state no reuse terms | unclear | E1 | no |
| `ccgt.investment.fom_share` | DEA Technology Data for Generation of Electricity and District Heating (technology_data_for_el_and_dh.xlsx) | Workbook carries no licence line; ens.dk pages state no reuse terms | unclear | E1 | no |
| `ccgt.investment.lifetime` | DEA Technology Data for Generation of Electricity and District Heating (technology_data_for_el_and_dh.xlsx) | Workbook carries no licence line; ens.dk pages state no reuse terms | unclear | E1 | no |
| `ccgt.investment.efficiency` | DEA Technology Data for Generation of Electricity and District Heating (technology_data_for_el_and_dh.xlsx) | Workbook carries no licence line; ens.dk pages state no reuse terms | unclear | E1 | no |
| `ccgt.investment.vom` | DEA Technology Data for Generation of Electricity and District Heating (technology_data_for_el_and_dh.xlsx) | Workbook carries no licence line; ens.dk pages state no reuse terms | unclear | E1 | no |
| `ccgt.investment.min_load` | DEA Technology Data for Generation of Electricity and District Heating (technology_data_for_el_and_dh.xlsx) | Workbook carries no licence line; ens.dk pages state no reuse terms | unclear | E1 | no |
| `ccgt.investment.start_time_warm` | DEA Technology Data for Generation of Electricity and District Heating (technology_data_for_el_and_dh.xlsx) | Workbook carries no licence line; ens.dk pages state no reuse terms | unclear | E1 | no |
| `ccgt.investment.start_time_cold` | DEA Technology Data for Generation of Electricity and District Heating (technology_data_for_el_and_dh.xlsx) | Workbook carries no licence line; ens.dk pages state no reuse terms | unclear | E1 | no |
| `ccgt.investment.ramp` | DEA Technology Data for Generation of Electricity and District Heating (technology_data_for_el_and_dh.xlsx) | Workbook carries no licence line; ens.dk pages state no reuse terms | unclear | E1 | no |
| `scgt.investment.overnight` | DEA Technology Data for Generation of Electricity and District Heating (technology_data_for_el_and_dh.xlsx) | Workbook carries no licence line; ens.dk pages state no reuse terms | unclear | E1 | no |
| `scgt.investment.fom_share` | DEA Technology Data for Generation of Electricity and District Heating (technology_data_for_el_and_dh.xlsx) | Workbook carries no licence line; ens.dk pages state no reuse terms | unclear | E1 | no |
| `scgt.investment.lifetime` | DEA Technology Data for Generation of Electricity and District Heating (technology_data_for_el_and_dh.xlsx) | Workbook carries no licence line; ens.dk pages state no reuse terms | unclear | E1 | no |
| `scgt.investment.efficiency` | DEA Technology Data for Generation of Electricity and District Heating (technology_data_for_el_and_dh.xlsx) | Workbook carries no licence line; ens.dk pages state no reuse terms | unclear | E1 | no |
| `scgt.investment.vom` | DEA Technology Data for Generation of Electricity and District Heating (technology_data_for_el_and_dh.xlsx) | Workbook carries no licence line; ens.dk pages state no reuse terms | unclear | E1 | no |
| `scgt.investment.min_load` | DEA Technology Data for Generation of Electricity and District Heating (technology_data_for_el_and_dh.xlsx) | Workbook carries no licence line; ens.dk pages state no reuse terms | unclear | E1 | no |
| `scgt.investment.start_time_warm` | DEA Technology Data for Generation of Electricity and District Heating (technology_data_for_el_and_dh.xlsx) | Workbook carries no licence line; ens.dk pages state no reuse terms | unclear | E1 | no |
| `scgt.investment.start_time_cold` | DEA Technology Data for Generation of Electricity and District Heating (technology_data_for_el_and_dh.xlsx) | Workbook carries no licence line; ens.dk pages state no reuse terms | unclear | E1 | no |
| `scgt.investment.ramp` | DEA Technology Data for Generation of Electricity and District Heating (technology_data_for_el_and_dh.xlsx) | Workbook carries no licence line; ens.dk pages state no reuse terms | unclear | E1 | no |
| `scgt.investment.start_cost` | DEA Technology Data for Generation of Electricity and District Heating (technology_data_for_el_and_dh.xlsx) | Workbook carries no licence line; ens.dk pages state no reuse terms | unclear | E1 | no |
| `sofc.stack.overnight` | DEA Technology Data for Generation of Electricity and District Heating (technology_data_for_el_and_dh.xlsx) | Workbook carries no licence line; ens.dk pages state no reuse terms | unclear | E1 | yes |
| `sofc.stack.fom_share` | DEA Technology Data for Generation of Electricity and District Heating (technology_data_for_el_and_dh.xlsx) | Workbook carries no licence line; ens.dk pages state no reuse terms | unclear | E1 | no |
| `sofc.bop.overnight` | DEA Technology Data for Generation of Electricity and District Heating (technology_data_for_el_and_dh.xlsx) | Workbook carries no licence line; ens.dk pages state no reuse terms | unclear | E1 | yes |
| `sofc.bop.fom_share` | DEA Technology Data for Generation of Electricity and District Heating (technology_data_for_el_and_dh.xlsx) | Workbook carries no licence line; ens.dk pages state no reuse terms | unclear | E1 | no |
| `sofc.bop.lifetime` | DEA Technology Data for Generation of Electricity and District Heating (technology_data_for_el_and_dh.xlsx) | Workbook carries no licence line; ens.dk pages state no reuse terms | unclear | E1 | no |
| `sofc.stack.efficiency` | DEA Technology Data for Generation of Electricity and District Heating (technology_data_for_el_and_dh.xlsx) | Workbook carries no licence line; ens.dk pages state no reuse terms | unclear | E1 | no |
| `sofc.stack.efficiency_degradation` | DEA Technology Data for Generation of Electricity and District Heating (technology_data_for_el_and_dh.xlsx) | Workbook carries no licence line; ens.dk pages state no reuse terms | unclear | E1 | no |
| `sofc.stack.min_load` | DEA Technology Data for Generation of Electricity and District Heating (technology_data_for_el_and_dh.xlsx) | Workbook carries no licence line; ens.dk pages state no reuse terms | unclear | E1 | no |
| `sofc.stack.start_time_warm` | DEA Technology Data for Generation of Electricity and District Heating (technology_data_for_el_and_dh.xlsx) | Workbook carries no licence line; ens.dk pages state no reuse terms | unclear | E1 | no |
| `sofc.stack.start_time_cold` | DEA Technology Data for Generation of Electricity and District Heating (technology_data_for_el_and_dh.xlsx) | Workbook carries no licence line; ens.dk pages state no reuse terms | unclear | E1 | no |
| `pemfc.stack.overnight` | DEA Technology Data for Generation of Electricity and District Heating (technology_data_for_el_and_dh.xlsx) | Workbook carries no licence line; ens.dk pages state no reuse terms | unclear | E1 | yes |
| `pemfc.stack.fom_share` | DEA Technology Data for Generation of Electricity and District Heating (technology_data_for_el_and_dh.xlsx) | Workbook carries no licence line; ens.dk pages state no reuse terms | unclear | E1 | no |
| `pemfc.bop.overnight` | DEA Technology Data for Generation of Electricity and District Heating (technology_data_for_el_and_dh.xlsx) | Workbook carries no licence line; ens.dk pages state no reuse terms | unclear | E1 | yes |
| `pemfc.bop.fom_share` | DEA Technology Data for Generation of Electricity and District Heating (technology_data_for_el_and_dh.xlsx) | Workbook carries no licence line; ens.dk pages state no reuse terms | unclear | E1 | no |
| `pemfc.bop.lifetime` | DEA Technology Data for Generation of Electricity and District Heating (technology_data_for_el_and_dh.xlsx) | Workbook carries no licence line; ens.dk pages state no reuse terms | unclear | E1 | no |
| `pemfc.stack.efficiency` | DEA Technology Data for Generation of Electricity and District Heating (technology_data_for_el_and_dh.xlsx) | Workbook carries no licence line; ens.dk pages state no reuse terms | unclear | E1 | no |
| `pemfc.stack.efficiency_min_load` | DEA Technology Data for Generation of Electricity and District Heating (technology_data_for_el_and_dh.xlsx) | Workbook carries no licence line; ens.dk pages state no reuse terms | unclear | E1 | no |
| `pemfc.stack.min_load` | DEA Technology Data for Generation of Electricity and District Heating (technology_data_for_el_and_dh.xlsx) | Workbook carries no licence line; ens.dk pages state no reuse terms | unclear | E1 | no |
| `pemfc.stack.start_time_warm` | DEA Technology Data for Generation of Electricity and District Heating (technology_data_for_el_and_dh.xlsx) | Workbook carries no licence line; ens.dk pages state no reuse terms | unclear | E1 | no |

## Proposed clearance text (options for the owner)

All options leave values and pack files unchanged. Text common to all: "The defaults pack uses cost and technical parameters from PyPSA technology-data v0.14.0 (Danish Energy Agency catalogues and further sources), as listed in the LG-20 review."

- **Option A (Recommended): clear the 25 CC BY rows now, ask DEA for the rest.** Covers the battery, high-c-battery, h2-tank, thermal-storage-molten-salt, electrolysis (FOM, lifetime, efficiency) and haber-bosch rows. Rests on the CC BY 4.0 line in the DEA storage and renewable-fuels workbooks. The app shows: "Source: Danish Energy Agency Technology Data, via PyPSA technology-data v0.14.0; CC BY 4.0; values converted by this application." The other 79 unclear rows stay a `shipped_rights_gap` until DEA (Teknologikatalog@ens.dk) answers in writing or the owner decides. Pro: only stated terms are relied on. Con: the generation, rooftop and process-heat rows (the most used) stay open.
- **Option B: clear all 104 sourced rows on the DEA public-catalogue basis.** Adds the 79 unclear rows, on the reasoning that DEA publishes the catalogues for general use and states no restriction. Needs the owner to accept the risk that no licence is stated; the 3 pack-authored rows need no clearance. Pro: closes LG01-R1 at once. Con: relies on silence, and the IEA, Morgan and guesstimate rows are not checked at source.
- **Option C: Option A plus mark the non-DEA rows assumed.** As A, and a follow-up ticket relabels the 4 rows with IEA, Morgan or guesstimate sources (`electrolysis.investment.overnight`, three `nh3-tank` rows) as `assumed` in a new pack version. Pro: the pack never presents an unverified third-party figure as sourced. Con: it changes pack data, so it needs its own ticket and a new pack version.
- **Option D: clear nothing until DEA replies.** Pro: no reliance on an unstated term. Con: leaves the gap open and gives the owner no usable clearance now.

Skipped: reading the DEA PDFs, any legal opinion on whether CC BY terms inside a workbook bind a derived CSV, and the register rebuild (step 5 of the ticket waits for the owner's recorded clearance).
