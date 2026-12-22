# H2 and ammonia walk 01: staged lcoh charges unbuilt electrolysers

Status: ready-for-agent
Severity: major
Evidence: seen live in the app and recomputed from the study solve

## What was seen

eh_h2_hub_staged headlines 2.594 EUR/kg. Charging electrolyser_new_2030 for 15 years and _2035 for 10 gives 2.338: (2.9008 M x 10 + 0.7257 M x 15 + 191.45 M) / 3,298,316 MWh. 2027 reads 1.69 with no new unit in service (0.55). Ammonia hub in-process: 1.725 against 1.449.

## Where to look

services/results/lcoh.py multiplies fixed cost by all horizon years and books it in every period; use period_utils.active_period_years. Same in lcoa.py (latent: Haber-Bosch has no fixed cost today). Plan sent to GK B (113). Draft test: tests/test_product_cost_active_years.py (its fixture is not right yet, see README).

## Repro

`../repro/`: rev-cost/oracle.py
