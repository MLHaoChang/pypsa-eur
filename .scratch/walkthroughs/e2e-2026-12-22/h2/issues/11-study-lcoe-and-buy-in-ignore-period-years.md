# H2 and ammonia walk 11: study lcoe and buy in ignore period years

Status: needs-triage
Severity: major
Evidence: reproduced in-process by a code-review subagent; not seen live

## What was seen

Staged study cost per MWh divides a whole-plan cost by one year per period (H2 staged 79.6, ammonia 71.7 EUR/MWh). Ammonia NH3 buy-in "over the horizon" reads 58,067 MWh against about 580,670.

## Where to look

pypsa-gui/backend/services/adequacy/eh_report.py:106-111, 415-450. Needs a decision on whether H2 and NH3 count as served energy.
