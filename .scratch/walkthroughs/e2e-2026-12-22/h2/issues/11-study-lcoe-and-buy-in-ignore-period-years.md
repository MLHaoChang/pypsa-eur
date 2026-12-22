# H2 and ammonia walk 11: study lcoe and buy in ignore period years

Status: needs-triage
Severity: major
Evidence: reproduced in-process by a code-review subagent; not seen live

## What was seen

Staged study cost per MWh divides a whole-plan cost by one year per period (H2 staged 79.6, ammonia 71.7 EUR/MWh). Ammonia NH3 buy-in "over the horizon" reads 58,067 MWh against about 580,670.

## Where to look

pypsa-gui/backend/services/adequacy/eh_report.py:106-111, 415-450. Needs a decision on whether H2 and NH3 count as served energy.

## Repro

`../repro/`: rev-study/test_study.py then rev-study/lcoe.py; rev-export/drive.py

Related, not the same defect: issue 26 of the data-centre Expert audit (`dc-expert/issues/26-lcoe-divides-new-plant-cost-by-all-owner-energy.md`, branch claude/e2e-dc-expert-1797910846) is about the finance engine's LCOE denominator (`services/finance/engine.py`). Both need one decision on which energy counts.
