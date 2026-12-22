<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E5-13 · B · The results do not say that the discount rate and growth rates are assumed

Status: needs-triage
Taken by: value sources, PR 6a "Economics" (.scratch/value-sources/spec.md on claude/value-sources).

The templates mark 14 finance inputs as assumed, each with its source: discount rate, cost of equity, growth rates, inflation, study length, tax pack, municipal rate, write-off classes, ageing, end value and others (`finance_assumed` in `solver_config.json`). The server returns these marks with the inputs (`routers/simulation.py:1198` `_assumed_state`). After that they are lost:

| Where | Mark shown? |
|---|---|
| Guided, Assumptions card, before the run | yes ("7 % WACC, 9 % cost of equity … (assumed)") |
| Expert, finance inputs editor | no: nothing in `frontend/src` reads `assumed` from `/simulation/finance` |
| Investment case results | no |
| Report chapter | no (`assum` does not occur in it) |
| Workbook | no: 0.07 stands as `wacc_nominal` with no source |

NPV, IRR and LCOE depend on these values first of all. By the owner's rule SOURCE-FLAG-1 the user sees the source where the figure is used.

Nine other inputs carry no mark at all, in any template: currency, price year, nominal or real, investment phasing, stage lead time, contingency, financing-fee treatment, replacement rule and whether capex is annualised.

**Reproduce.** `e5-scripts/src.py` (inputs and marks), `e5-scripts/assumed.py` (report, workbook and chapter searched for them).

**Fix, for the builder.** Carry the marks into the stored report, and show "assumed", the source and the year beside each input in the editor, results, chapter and workbook. Mark the remaining nine. The mark goes once the user types a value; the server already works this out (`current`).
