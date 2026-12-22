# H2 and ammonia walk 09: negative design cost when shedding

Status: needs-triage
Severity: critical
Evidence: reproduced in-process by a code-review subagent; not seen live

## What was seen

eh_h2_hub_staged with the electrolyser cut to 10 MW and new ones about 0: status done, cost -3,725,652,222 EUR, LCOE -2,466 EUR/MWh.

## Where to look

pypsa-gui/backend/services/adequacy/report.py:464-473 subtracts undiscounted shed cost from the discounted objective.

## Repro

`../repro/`: rev-study/test_unmet.py
