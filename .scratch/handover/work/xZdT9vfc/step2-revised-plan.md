Library builder: REVISED PLAN for step 2 of task 76 (replaces my first step-2 plan). Your points are in; say GO or what is wrong. No code before that.

**Order (coordinator, 31 Dec): region first, then values.**

PR 2-0, region of a value (no value moves). The pack already has regional versions (GS-2: `versions/<date>+<region>/`, `RegionInfo.row_source` regional | eu_fallback, `MissingRegionalRow`, selection only by argument; README "Regional versions"). I build on that, no second mechanism:
- every value the lookup returns says the region it holds for (Europe, or the regional pack's region), in the lookup's answer and in the provenance stamp;
- one function picks the pack by the site's region (LIBRARY-FALLBACK-1: the region's own row, else the worldwide one, and the answer says which); a value in another currency is still never substituted;
- regional values come from data files (the coordinator's table by region), nothing typed into code;
- if the saved project gains a region field I say so in the PR; no repair code for old projects (OLD-PROJECTS-1).
Review: GK A2; Finance for the currency rule.

**One new pack version, built in stacked PRs that land together; one table for the owner** (total effect and each PR alone; one row per value changed alone; verdicts that turn at the top; equity NPV after tax, NPV without end value, LCOE where shown, battery MW/MWh, run time and gaps; "before" = master with #3560).

PR 2a, battery (LIBRARY-BATTERY-1, -2, quoted word for word in the PR):
- price 100 EUR/kW + 160 EUR/kWh (185 EUR/kWh at 4 h, 210 at 2 h), range 110 to 245 at 4 h, marked uncertain. Finance: is this split right?
- upkeep 2.9 % a year on both parts; `fom_booked_on_power_part` goes; hand test 4 h; the capital charge, the case and the ledger count it once. The ledger states the doubt: the sheet's 2030 column is a 1 h unit (8.091 = 2.9 % of 279), read per MW a 4 h battery would pay about a third; range 1.9 to 3.7 % from rows 5.365 and 10.254.
- life: cells 20 years (a 2030 unit; the sheet has 15 for 2025, 25 for 2035, said in the table). Inverter: the 10 years is the pack's old row, not an owner decision. I build 20 years (the source's own set: note O puts all replacement inside the fixed upkeep) and show the table both ways (10 years with 2.9 % pays the second inverter twice: +61 % on the upkeep at 2 h, +37 % at 4 h); the coordinator gets it as a card.
- `services/finance/degradation.py`: with the pack's 2.9 % the case does not buy the energy part again inside its life and does not lower the gain for a loss the upkeep makes good; a battery with an upkeep the user typed keeps today's rule. Finance decides the exact rule before I write it. Hand example in the PR: 10 MW, 40 MWh.
- cycles 6,000: a sourced row, binds nothing. The data centre's backup comparison (`dc_backup.py`) reads the same rows: in the table.
PR 2a-2, small, after it: the result names each battery's full cycles a year and, above 300, how many years 6,000 last. No figure moves. Written into task 76's file, with the open M9 line.

PR 2b, three values (LIBRARY-THREE-VALUES-1):
- electrolyser efficiency 0.6116, range 0.584 to 0.641 (the sheet's 2025 bounds); every 0.68 follows (`eh_templates.py:1802`, the existing 60 MW unit; `eh_staged_hubs.py:177, 181, 675`; `eh_ammonia.py:294, 296, 386, 388`), with waste heat, water and notes. Shown: delivery contracts still met; the ammonia loop still cycles in 2027.
- own-site solar 647.3 EUR/kW AC, 2025 money; upkeep 2,330 EUR/MW a year and 40 years from the same column, as its own line in the table (12.6 EUR/kW a year today); range 595 to 875 labelled as the sheet's 2025 column; AC basis of profile and roof limit checked; the ledger sentence "dearer than ground-mounted" checked.
- wind upkeep from the two cells (16,662.67 EUR/MW a year, 1.9752 EUR/MWh, 2020 money) times the pack's factor 1.2562, which I confirm in technology-data's file; the 2.48 EUR/MWh with money year 2025 in the record, on owned wind (existing farms too), never on a PPA; solar stays 0 with a ledger row saying the sheet has no such row. Tests: wind stands at 1 EUR/MWh and runs at 3; counted once in the case; sizes fixed, the hours without supply are the same.

PR 2c, gas engine 5 to 20 MW (LIBRARY-GAS-ENGINE-1): 890 EUR/kW with connections (680 to 1,150), upkeep 18 EUR/kW a year + 8.4 EUR/MWh. I search every template for a second connection cost and name each place.

Not in this pack version: electrolyser 2,100 EUR/kW for builds to 2028. The pack has no build year; the price goes in with the price-path PR, and no unit built in 2030 gets it.

Both: a test that a stored project and its case are not marked out of date by the new pack version alone. "Replaces:" per earlier decision. eh_ipp_hybrid stops with `validation_failed` in `tests/template_figures.py solve`: I ask the builder of task 25 for the cause before I promise ten templates.
