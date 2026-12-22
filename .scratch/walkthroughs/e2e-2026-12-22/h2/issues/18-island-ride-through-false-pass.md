# H2 and ammonia walk 18: island ride through false pass

Status: needs-triage
Severity: major
Evidence: reproduced in-process by a code-review subagent; not seen live

## What was seen

eh_h2_hub with fixed small batteries: the island rows are skipped, yet ride-through passes at zero cost. A pass also stays after the network is edited. eh_h2_hub_staged: the page says to run the island study, which then answers a raw 422 (multi-period).

## Where to look

services/adequacy/grid_readiness.py:2446; services/solver/island.py:624,701. Also grid_readiness.py:2237: a 91.7 against 96 Mvar shortfall reads unknown.

## Repro

`../repro/`: rev-grid/test_h.py, test_d.py, test_b.py
