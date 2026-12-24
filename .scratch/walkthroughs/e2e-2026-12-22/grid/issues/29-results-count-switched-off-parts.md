# Several results still count switched-off parts

Status: fixed (claude/switched-off-results)
Severity: major
Review: GK B
Area: grid (e2e walkthrough 2026-12-22)

## Evidence

second-pass review of #3073: the same network solved without and with dead parts, and the result routes compared.

| result | without | with |
|---|---|---|
| `losses`: total demand, MWh | 520 | 828 |
| `load_shape`: load served, MWh | 520 | 828 |
| `load_shape`: excess, MWh | 40 | 1240 |
| `energy_flows`: destinations, MWh | 520 | 828 |
| `energy_flows`: storage change, MWh | 0 | -230, and two more balance checks fail |
| `curtailment`: dead wind generator, MW | no row | 300 per hour |
| `carrier_kpis`: wind curtailment, staged, MWh | 0 | 1680 |
| `objective_decomposition`: fixed cost of existing assets, EUR | 19 | 1015 |
| `copt`, `fmea_modes`: unserved energy, MWh | 1.20 | 1.97 |

## What is wrong

These readers do not look at `active`. `economics_by_carrier` (flat), `asset_economics` and the `firm_power` cost split also charge fixed cost for dead parts, and the `displayed/*` views carry the same figures. The `cost_breakdown` totals, system cost, total emissions and line congestion rent are right.

## Fix

Leave inactive parts out in each reader, with the comparison above as the test.
