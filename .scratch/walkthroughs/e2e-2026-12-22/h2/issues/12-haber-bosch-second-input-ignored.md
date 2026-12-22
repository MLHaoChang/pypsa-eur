# H2 and ammonia walk 12: haber bosch second input ignored

Status: needs-triage
Severity: major
Evidence: reproduced in-process by a code-review subagent; not seen live

## What was seen

Expert Economics: Haber-Bosch energy -513,674 MWh (correct +3,473,351), no LCOE. Asset export: net profit 379.2 M against 96.9 M, efficiency 4.04; capacity factor counts years before the unit exists.

## Where to look

services/results/asset_economics.py:820-845; services/asset_results/compute.py:1476,1526,774,1490.

## Repro

`../repro/`: rev-cost/econ.py, rev-export/drive.py
