<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E2-08 The low-voltage factor names no edition, and two parts disagree at exactly 1 kV

Status: ready-for-agent (1 kV is in #3204; the factor 0.90 is not)
Rank: B
Size: S

**What.** Below 1 kV the minimum case uses c = 0.95 with a tolerance of 10 %. To my knowledge the 2016 edition of IEC 60909-0 gives 0.90 for the 10 % tolerance and 0.95 for 6 %; 0.95 for both is the 2001 edition. I could not check this against the text (no open source found). If it holds, minimum currents on low-voltage buses are 5.6 % too high against the current edition.

At exactly 1.0 kV the sequence networks (`island_sc_seq.c_factor`, `vn_kv > 1.0`) take 0.95 and pandapower (`< 1.`) takes 1.0, although the docstring says "as pandapower".

**Needs.** Someone with the 2016 text to read Table 1.

**Fix.** Name the edition in the assumptions; one shared function for the factor.

**Confirmed 2026-12-23.** 0.90 at 10 % tolerance is in the 2016 and the 2026 edition: see `../e2-iec-factors.md`. The rank goes from D to B: the minimum current on buses up to 1 kV is 5.6 % too high, and only the assumptions list hints at it.
