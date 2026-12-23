<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E5-32 The British, Canadian and American price sets call a gas turbine "gas genset"

Status: needs-triage
Rank: B proposed (finance confirms)
Found by: the builder of E5-31

From defaults pack 2026-12-25 the EU's `gas-genset` is a gas engine (E5-31). The regional packs (`ca_federal`, `uk`, `us_federal`) still carry a simple-cycle gas turbine under that name: CER "simple cycle", DESNZ OCGT 300 MW and EIA's 419 MW H-class turbine. Their efficiency comes from the EU base version (2026-12-19 or earlier), so it is still the turbine's 0.41. Price and efficiency therefore match today; they would stop matching if the base moved to 2026-12-25 or later.

**Do:** with finance: name the regional rows for what they are (`scgt`), and give `gas-genset` an engine's values from the same three cleared sources where they have them (DESNZ and EIA both treat reciprocating engines; not read yet). Where a source has none, the row stays missing and the program says so. No EU price in another currency.

**Until then:** no regional pack may move its EU base past 2026-12-24.

**Done when:** no regional row named engine holds a turbine's value, each row names its source cell, and saved projects keep what they stored.
