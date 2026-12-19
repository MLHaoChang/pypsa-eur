<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# LG-18 research record (baseline master 1468f8a1, 2026-12-19)

Source files re-downloaded and hashed today; each equals the hash already in its `2026-10-26` manifest (cleared, owner_clearance 2026-10-21, decision G2 for DESNZ; CER and EIA as in the existing manifests).

| Region | File | sha256 | Cells (key -> locator) | Money | Decision |
|---|---|---|---|---|---|
| uk | annex-a-additional-estimates-and-key-assumptions-2025.xlsx | a6233e478d7d1b1c6471781a397e8ba2d3bed511e2eccfb597edb2011ecf20ea | AH8 (20) + AH20 (1000) overnight GBP/kW; AH34 (16000) + AH36 (2500) GBP/MW/yr FOM; AH6 (25) life; AH35 (5) VOM GBP/MWh. Same cells in X and AC. | real 2024 GBP, 2030 commissioning, Medium | GO read/apply for ccgt |
| ca_federal | ef2026-cost-data-electricity.csv | 3e84a4336bb9d6ab64a9621f19d2d0a697f738aacbd98ebe47aff67e9f261927 | 'Natural Gas Combined Cycle' ON/CM/2030: Overnight 2087.42, FOM 72.98, VOM 3.62, Lifetime 30 (Connection 86.74 excluded) | Dollar Year 2025 CAD | GO |
| us_federal | capital_cost_AEO2025.pdf | ad9127130fece93d3c2d9e203fc0176fcfc5e4d4dccc61d6576107f2d2df96ec | Table 1-2 case 6: $921/kW, FOM $15.51/kW-yr, VOM $3.33/MWh; no lifetime | 2023 dollars (report p. 'expressed in 2023 dollars') | GO (lifetime eu_fallback) |

Not admitted (NEEDS INFO): scgt (no exact key map beyond the gas-genset rows already priced from the same OCGT cells); battery, electrolysis, heat, campus (sources price whole systems or are absent); CCGT efficiency (heat rates HHV/unstated); CCGT start cost and operating ranges (EUR-only upstream; refused, never converted). No FX conversion anywhere.

Convention parity (GK B L3): the existing OCGT rows and the new CCGT rows cite the same cell roles per field (UK: pre-dev + construction, FOM + insurance, infrastructure excluded; CA: Overnight Capital Cost field only, Connection excluded; US: Capital Cost column). Pinned by tests.

Oracle: Decimal literals in `test_library_defaults_pack_regional_ccgt.py`, written from the cells above (e.g. UK fom_share (16000+2500)/1000/1020 = 1.8137 %/yr).

Reader audit (L7): non-test callers of `load_defaults_pack(region=...)` / `price_from_pack` / `pack_prices` / reference_catalogue all pass an explicit version; a test greps for any that does not. Saved results keep `pack_version` pinned.
