# 'System mean 136.6 EUR/MWh' is the unweighted average of the three bus means

Status: needs-triage (rechecked 2026-12-22: still present (read in code))
Severity: polish
Area: results (e2e walkthrough 2026-12-09)

## What I saw

Data-centre template, Guided > Capacity expansion > Costs & prices > Prices. Bus table: it_bus 166.67, dc_mv 165.00, grid 78.26 EUR/MWh. The tile 'System mean' reads 136.6: (166.67 + 165.00 + 78.26) / 3. The load sits on the 166.67 bus.

## Why it matters

'System mean' reads as what the site pays. A load-weighted mean would be about 166; the 11 kV and 33 kV buses carry no price of their own (the loss and tier steps), and the 132 kV grid bus pulls the average down by 30.

## Suggested fix

Say what it averages ('mean over buses') or weight by load. Needs the price owner to say which is meant; I did not read the engine.

Shots: shots/06-guided-prices-light.small.png
