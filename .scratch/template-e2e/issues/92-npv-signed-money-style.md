<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 92 The Investment NPV "-€ 2.4 m" differs from the "€16.31 M" amount style

Status: done
Review: UX
Size: S
Source: UX (48) follow-up from the review of #2698 (PRICE-TILE-1)

## What

The Investment NPV is formatted by `signedMoney` (`utils/money.ts:43`; a second `signedMoney` lives in `pages/results/TornadoChart.tsx:33`) as "-€ 2.4 m", while other amounts read "€16.31 M": a different sign form, spacing and unit case on one screen.

## Acceptance

- Signed amounts use one helper whose sign, spacing and unit case match the unsigned amount style (and the duplicate helper goes).
- Tests pin both forms; Guided and Expert shots of the Investment headlines.

## Outcome (UX-EASIER-1)

UX ruling (ce) keeps `money()` and `fmtCurrency` as two styles, so the NPV stays "-€ 2.4 m". The duplicate `signedMoney` in `TornadoChart.tsx` is gone and the sensitivity chart writes its minus as "-".
