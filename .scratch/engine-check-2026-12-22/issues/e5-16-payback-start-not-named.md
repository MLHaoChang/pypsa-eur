<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E5-16 · D · Payback does not say that it counts from the financial close

Status: needs-triage

The payback is counted from the financial close, on equity cash after tax. For `eh_ipp_hybrid` it reads 13.1 years; counted from the start of operation it is 11.1. Both are common. The label and its explanation ("Years until the cumulative equity cash after tax and financing turns positive", `services/figure_words.json:58`) do not name the starting point, and the report chapter says only "Payback (years)" (`services/reports/chapters.py:150`). The figure itself is right by hand (`e5-scripts/same.py`).

**Fix, for the builder.** "Payback from financial close (equity, after tax)" in all places.
