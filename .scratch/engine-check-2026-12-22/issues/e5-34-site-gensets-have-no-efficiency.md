<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E5-34 The general site's gensets have no efficiency, so their CO2 is too low

Status: needs-triage
Rank: B proposed (finance confirms)
Found by: the builder of E5-31

`project_templates/eh_site.py` adds the gas and diesel gensets without an efficiency, so PyPSA takes 1.0. The carrier's CO2 is per MWh of fuel (gas 0.20 t, diesel 0.27 t). A gas engine then emits 0.20 t per MWh of electricity instead of 0.20 / 0.48 = 0.417 t. The running cost is not affected: it is given per MWh of electricity. A CO2 price in the solver settings is charged on the too low figure as well. The data centre templates had the same fault and were corrected (DC template review 03).

**Do:** give both kinds the library's efficiency (`gas-genset` and `diesel-genset`), the existing units included, and say it in the list of assumptions.

**Done when:** a test shows CO2 per MWh of electricity = carrier CO2 / efficiency for both fuels, and the solved plan without a CO2 price or limit is unchanged.
