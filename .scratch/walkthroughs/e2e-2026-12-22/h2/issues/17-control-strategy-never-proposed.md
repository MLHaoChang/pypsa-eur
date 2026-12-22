# H2 and ammonia walk 17: control strategy never proposed

Status: needs-triage
Severity: major
Evidence: reproduced in-process by a code-review subagent; not seen live

## What was seen

"the grid-strength study gave no fault level at HUB" on all three templates, though the intact level is 1,458 MVA: the only N-1 outage islands the hub, so the worst case is empty.

## Where to look

pypsa-gui/backend/services/control_strategy.py:118-150.

## Repro

`../repro/`: rev-grid/test_e.py
