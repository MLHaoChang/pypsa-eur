# H2 and ammonia walk 16: network tariff shown as profit

Status: needs-triage
Severity: major
Evidence: reproduced in-process by a code-review subagent; not seen live

## What was seen

grid_import shows the network tariff as net profit (H2 staged 19.80 M, hub 0.25 M, ammonia 2.40 M). The live hub workbook agrees: 251,649 EUR net profit. Compare electrolysis LCOE omits electricity (hub 0.0 against 48.1).

## Where to look

services/results/asset_economics.py:863,880; compare/economics.py; CompareView.tsx:1727.

## Repro

`../repro/`: rev-cost/more.py, rev-cost/econ.py
