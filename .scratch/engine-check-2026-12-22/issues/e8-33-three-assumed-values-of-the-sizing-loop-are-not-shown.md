<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E8-33 (D): three assumed values steer the sizing loop and no result names them

Status: needs-triage

Taken by: value sources, PR 7a

**What is wrong.** The intent comparison lists its inputs with their source, and marks the assumed X/R. Three more values steer the loop's checks and cuts and appear nowhere. The request has no field for them.

| Value | Where it acts | Set in |
|---|---|---|
| Reactive share of the load swing, 0.1 | flicker, and the cut that sizes the STATCOM | `TAN_PHI_SWING_ASSUMED`, used when the load envelope has none |
| Lowest effective short-circuit ratio, 3.0 | the check, and the smallest grid-forming MVA | `ESCR_MIN` |
| Credit of 1.2 per MVA of grid-forming converter | the same | `GFM_CREDIT` |

By the formula in the code, with 100 MW behind 150 MVA: the check needs 125 MVA of grid-forming converters with the credit of 1.2, and 150 MVA with a credit of 1.0. Not run as a case.

**Lines.** `services/adequacy/sizing_loop_runner.py` lines 76 to 79 and `_tan_phi`; `pages/IntentComparisonSection.tsx` `InputsUsed`.

**Fix.** Add the three to `inputs.sources` as assumed, so that the page's own line lists them.
