<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# LG-14 source record: ComStock medium office, Massachusetts

Retrieved 2026-12-19. Decision: **GO for reference/apply as a `library` load shape** (owner decision LG14-COMSTOCK, 2026-12-19). Not customer meter data.

| Group | Record |
|---|---|
| Identity | NREL (now NLR) End-Use Load Profiles for the U.S. Building Stock, OEDI submission 4520, DOI 10.25984/1876417. Release `2025/comstock_amy2018_release_3` (published 2025-12-05, AMY 2018 weather). File `…/timeseries_aggregates/by_state/upgrade=0/state=MA/up0-ma-mediumoffice.csv`, sha256 `2091bcc35fae6513e1560bef5283fcdde6b365b94fe54ea147978e43a7d0b7a8`, 35,040 rows, 264 models. Release `README.md` sha256 `1a7f34d5316fd4329f78e5fca86bbf3f5325dd6685e2c654b55e4e28d3c3974a`; `manifest.json` `dddf36a4f55ead129f5e925eb7151cb5323ec95910be25472cb22ab409614827`; `citation.txt` `d6a35f80f25d78d9edbacedacc84eece20b34f995bf097ccedf34e9db411de30`. |
| Rights | `citation.txt` and `manifest.json` of the release state CC-BY-4.0. Attribution text as in the owner decision. Register entry added by `build_register.py`. `automatic_import_approved=false`. |
| Extraction | Columns `out.electricity.{cooling,heating,total}.energy_consumption.kwh` and `out.natural_gas.total.energy_consumption.kwh` (kWh per 15 min, state aggregate of the cohort). Recipe `extract_comstock.py` (checks the file hash, one complete 2018, end uses sum to the total within 0.5 kWh). Output rounding 6 decimals. |
| Temporal | 15-minute stamps are period ENDING (first 2018-01-01 00:15, last 2019-01-01 00:00). The release does not state a clock. **Inferred** local standard time (UTC-5, no DST) from the exterior-lighting sunrise/sunset switching; it stays an inference. The shipped tables are month x daytype x hour means, so no 15-minute data ships. |
| Applicability | Modelled, calibration-informed simulation of 264 Massachusetts medium offices in the 2018 weather. Not transferable to other climates without a stated decision. |
| Use | `load_archetypes.py`, archetype `library`, `profile_id` `comstock_ma_office_*`; tests `test_profile_gen_load_comstock.py`. |
| Known issue | Release 3's one known issue (no service water heating in California) does not touch Massachusetts. Older release 2024 R2 was not used (superseded, no authored README). |
| Not done | No check against measured meter data; no independent domain calibration; clock is inferred. |
