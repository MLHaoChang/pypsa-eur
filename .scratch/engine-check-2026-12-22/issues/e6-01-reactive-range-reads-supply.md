<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E6-01 — The readiness reactive row never looks at the site's own reactive power

Status: needs-triage
Rank: A
Area: E6

## What is wrong

The row "Reactive power range at the PoC" passes when the inverters that offer voltage control can supply at least `q_range_demand` × import. For a demand site the clause (Regulation (EU) 2016/1388, Article 15(1)) is a band: the site must be able to run steadily inside a range no wider than 48 % of the larger capacity. The question is whether the site's exchange fits in the band, after any correction. The campus study reads the same number that way (|Q| ≤ limit). The row therefore fails sites that comply and passes sites outside the band.

This is the reverse of issue 26, where a generating plant is judged by the demand rule.

## Reproduction

`repro/e6/e6_01_reactive.py` (run from `pypsa-gui/backend` with `PYTHONPATH` = that folder and the repo root).

40 MW connection, EU profile, band ±19.20 Mvar. Site Q by hand is P·tan(acos pf) at full import.

| Batteries, each | Site pf | Readiness row | Site Q | Right, before correction |
|---|---|---|---|---|
| 1 MW | 0.97 | 1.64 ≥ 19.2: warn, "Short by 17.56 Mvar" | 10.02 | inside |
| 200 MW | 0.80 | 67.05 ≥ 19.2: pass | 30.00 | outside; not looked at |

The 200 MW case may comply once the inverters correct it; the row cannot tell, since its number is the same at pf 0.97 and 0.80. Second route: the campus study passes `pcc_reactive` on its demo site (11.5 of 21.8 Mvar) with 0 Mvar from inverters.

## Who sees it

Readiness card, and its count of rows passed.

## Line at fault

`pypsa-gui/backend/services/adequacy/grid_readiness.py` 2250-2307 (`_reactive_row`), `RULE_REACTIVE` line 182.

## Fix

For a demand site, judge the site's Q at the connection, less what the inverters can correct, against the band; read `unknown` without a campus result or load Q. Keep the capability test for generating plants (issue 26).

## Test

Two sites with the same batteries and different load power factor must not share a verdict when one is outside the band after correction. It fails today, so it stays out of the suite.
