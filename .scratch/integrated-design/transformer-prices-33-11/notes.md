<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Issue 06, condition 7: prices of the larger 33/11 kV transformers (TRAFO-PRICE-1 and -2)

- Source: Ei, *Normvärdeslista elnät 2024-2027*, sheet "NVL RP4". It has no 24-36/12 kV unit above 25 MVA. 1 SEK (2022) = 0.10378 EUR (2025), rounded to 100 EUR.
- 16, 20 and 25 MVA take the 52/12-24 kV class: 592,200, 773,800 and 850,000 EUR, before 857,200, 782,500 and 1,135,400 (Ei's own 24-36/12 kV rows). Ei describes both classes in the same words and asks more for the lower voltage at these three sizes only; 4 to 10 MVA keep their own rows, which are the cheaper ones.
- 31.5 and 40 MVA take the 52/12-24 kV class: 936,200 and 1,034,500 EUR, before 1,173,600 and 1,360,800 (an extrapolation). `make_pack_2026-12-24.py` built the library rows and the defaults pack.

## Ready, waiting for E6-15 and the search (issue 08)

A single transformer isn't asked what happens when it fails, so these two would replace three units by one in both data centres. All marked assumed.

| Unit | Row | SEK (2022) | EUR (2025) |
|---|---|---|---|
| 63 MVA | R-NR-T-2-8, 52/12-24 kV | 12,347,704 | 1,281,400 |
| 63 MVA, the other class | R-NR-T-4-6, 123-145/12-24 kV | 14,550,720 | 1,510,100 |
| 80 MVA | R-NR-T-4-7, 123-145/12-24 kV (52 kV ends at 63 MVA) | 15,936,674 | 1,653,900 |

80 MVA at 11 kV is about 4,200 A: the 11 kV bay in the library may be too small and too cheap.
