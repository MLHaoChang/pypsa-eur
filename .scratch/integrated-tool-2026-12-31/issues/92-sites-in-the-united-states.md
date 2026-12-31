# Sites in the United States

Status: ready-for-agent
Blocked by: PR 1: -. PR 2: 77. PR 3: 45
Size: 3 PRs
Can start before the new pages: PR 1 yes

Package B9 of `../plan.md`, step 2 (PR 1), 4 (the rest) of its order. Builder track: **Library**. Led by: planning lead. Reviewed by: Finance, GK GridSpine, GK A2, SP20.

## What

Checked on master 01dbd662. **There already:** 60 Hz through the grid engine (`datacenter-grid-readiness` 09, #686 and #692), US price packs in USD, the federal tax pack with depreciation, credits for clean electricity and the end of the wind and solar credits (`finance/packs/us_federal.py`), utility tariffs from the US database.
**Missing:** the fuel cell credit and the hydrogen credit with its end date have no row in that pack; a minimum bill on the contracted demand can't be entered (a `Ratchet` counts a share of the actual peak, `models/commercial.py:289`); gas prices per million BTU on the higher heating value aren't converted anywhere.

PR 1, money: fuel cell credit (30 %) and hydrogen credit with the date by which construction must begin (`.scratch/library-review-2026-12-31/src-us.tsv`, line 6071), each with the law's text; minimum bill as a share of the contracted demand, for grid and generation apart (Virginia: 85 % and 60 %; the builder opens the tariff first); gas price entered on either heating value, stored on the lower one, both shown.
PR 2, data: US values by region or state where the library has them, else worldwide, named (LIBRARY-FALLBACK-1); equipment at 13.8, 34.5, 138 and 230 kV.
PR 3, start: a place in the US sets USD, 60 Hz, US voltages, the tax pack, tariff database and grid rules together, shown as one list the user confirms.

## Done when

- 100 MW contracted, 40 MW used, 85 %: 85 MW billed.
- 5 USD per million BTU on the higher value = 18.9 USD/MWh on the lower one (0.293071 MWh, 0.90). By hand.
- A US data centre from start to result without one European value that isn't named as such.
- A credit after its end date gives 0 and says why.

## Takes in

US points of the coordinator, 31 December

## Not in it

State taxes. A US example site as a template.
