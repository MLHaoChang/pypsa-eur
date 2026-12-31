Task 92 (sites in the United States), PR 1 of 3: money. Order: `.scratch/integrated-tool-2026-12-31/issues/92-sites-in-the-united-states.md` on `claude/merge-batches-list`.

## Changes proposed in this Pull Request

### Summary

```
finance/packs/us_federal.py   + fuel_cell_itc            30 %, construction after 31 Dec 2025
                              + clean_hydrogen_credit    construction must begin before 1 Jan 2028
finance/incentives.py         fuel cell → 30 % flat (no wage-rule step); hydrogen → 0 + reason (the date, or "not valued")
models/commercial.py          TariffItem.minimum_demand = {share, contracted_kw}
commercial/tariff_engine.py   billed = max(peak, ratchet floor, share × contracted)
commercial/lp_bindings.py     the same floor as one constant row per key (existing row kind)
commercial/hub_allocation.py  a binding minimum is split as the month's own peak, flagged as the app's choice
services/fuel_basis.py        gas price per MWh or million BTU, higher or lower heating value (new, nothing calls it yet)
```

### Sources, each opened on 31 December 2026

| Figure | Source | State |
|---|---|---|
| Fuel cell credit 30 %, not adjusted; construction after 31 Dec 2025 | Pub. L. 119-21 §70513(f) (new 26 U.S.C. §48E(j)) and §70513(g)(4), govinfo.gov | confirmed |
| Fuel cell: at least 0.5 kW, efficiency above 30 % | 26 U.S.C. §48(c)(1), law.cornell.edu | confirmed |
| Cap of 1,500 USD per 0.5 kW (§48(c)(1)(B)) on the new credit | worded for the §48 credit | **not confirmed**, not applied, flagged in every result |
| Hydrogen credit: construction must begin before 1 Jan 2028 | Pub. L. 119-21 §70511; 26 U.S.C. §45V(c)(3)(C) | confirmed |
| Hydrogen credit: 0.60 USD/kg × 20 / 25 / 33.4 / 100 %, ×5, 10 years | 26 U.S.C. §45V(a), (b), (e), law.cornell.edu (uscode.house.gov answered 404) | confirmed, stored in the pack, not computed |
| Foreign-entity rule for the hydrogen credit | not read | **not confirmed**; the flag is asked for per incentive before the technology is looked at, as on master |
| Minimum bill 85 % distribution, 85 % transmission, 60 % generation of contracted demand | Virginia SCC Final Order, Case PUR-2025-00058, 25 Nov 2025, "Minimum Demand Charges" (read in a copy outside scc.virginia.gov) | order confirmed; Dominion's Schedule GS-5 sheet is not on its rates page: **not confirmed** |
| 1 million BTU = 0.293071 MWh; lower / higher heating value 0.90 | the order's figures; 0.90 is a named default the caller can replace | as ordered |

The shares of the minimum bill are inputs; no Virginia value is stored anywhere.

### Evidence

- **Before:** a fuel cell under the US pack: `incentive_technology_unclassified`, no credit. A demand item can't bill less than a share of the actual peak.
  **After:** `tests/test_finance_incentives_us_fuel_cell_hydrogen.py`, `tests/test_minimum_demand.py`, `tests/test_fuel_basis.py`:
  - 100 MW contracted, 40 MW used, 85 % → 85,000 kW billed (grid), 60,000 kW (generation); the optimisation bills the same and its cost equals the bill.
  - 5 USD per million BTU on the higher value = 17.06 USD/MWh on the higher = 18.96 USD/MWh on the lower one.
  - Hydrogen credit, construction from 1 Jan 2028: 0 and `incentive_ineligible:…:hydrogen_construction_begins_before_2028-01-01:<asset>`; before that date: 0 and `incentive_not_valued:…:hydrogen_credit_per_kg:<asset>`.
  - With the minimum at 85 MW the optimisation builds no battery for the demand charge; tiers and a ratchet beside the minimum give the same bill in the optimisation and the settlement.

### Existing projects

- A tariff without `minimum_demand` has the same hash, the same LP rows and the same bill (tested). It also serialises byte for byte as before, so shipped template files and stored configs don't change.
- US cases get the same numbers: a production credit on electrolysis gave 0 and still gives 0 (the reason is now the date or "not valued"); solar beside an electrolyser keeps its credit (tested). `H2 electrolysis` and `fuel_cell` were unclassified carriers (no result) and are now classified.
- The US pack's hash changes (rules were added; pin updated in `tests/fixtures/investment_case/pack_hashes.json`), so a stored US case reads as built with an older pack until it is run again.

### Minimum bill: what the gatekeeper asked for

One window over all hours only (months may be named), cost on import, per kW and month; other items are refused by name. A demand item has no kVA unit, so there is no power-factor case. An unknown peak stays unknown. More used or more connection planned than contracted is a note beside the bill (`contracted_demand_exceeded`, with its sentence in the study's table; the figures stand in the bill lines, the code carries none because the vocabulary check takes plain codes only). One contracted figure holds for all stages and the LP says so when there are several (`minimum_demand_one_contract_for_all_stages`). The LP row and the record name the floor (`ic_minimum_demand_*`, `minimum_mw`), not a ratchet. The words for these codes on screen come with the UI PR.

### Mutants (`scripts/coord/mutants.py`, run on 0ebb8051)

Killed of made: incentives 40/55, tariff_engine 18/23, lp_bindings 11/19, hub_allocation 11/35, models/commercial 26/29, fuel_basis 27/29. Every real gap among the survivors has a test since this head: the note for several stages (LP), a ratchet above the minimum and a month without import (hub split), two windows and a yearly unit (model), a grant on the fuel cell and the phase-out share beside other assets (credits), an unbounded planned connection (bill), a heating-value ratio of 1.

Survivors left, each with the same result either way:
- tolerance edges (`>` against `>=`, `1e-9` factors) in the hub split and the contract note;
- `isfinite(billed)` before the floor in the bill: `max(nan, x)` stays unknown;
- `r["key"] in out` in the LP record: every key of the spec is in the record;
- `isfinite` on the heating-value ratio: the range check refuses the same values;
- the "rule not in the pack" paths of the two credits: the US pack always holds the rows;
- a floor without a ratchet and without a minimum in the hub split (cannot occur: nothing else raises the billed demand above the peak).

### Second pass

`services/library/live_parse_sandbox.py::_rules_match` refuses a tariff read from a document that carries a minimum bill, as it refuses a ratchet (tested).

### Not in this PR

- The input fields (minimum bill in the tariff builder, unit and heating value at the fuel price): a small UI PR with the UX reviewer.
- Valuing the hydrogen credit: a case holds no hydrogen in kg (only generators have energy) and no lifecycle emissions rate.
- The app's own templates model a fuel cell as a generator with carrier `gas` or `H2` (`project_templates/eh_templates.py`), which the pack can't tell from a turbine: such an asset gets the 30 % only once its carrier says fuel cell.
- A production credit on a fuel cell: not established (no rule read).
- For the PR with the input fields (finance): the minimum bill also binds the "today" side of a case; an investment credit on an electrolyser (§48(a)(15) election) should read "not valued", not "technology".

### Merge danger

**Door:** two-way. **Blast radius:** US investment cases, demand charges.

## Checklist

- [x] Changes are tested locally and behave as expected.
- [x] Code and workflow changes are documented.
- [x] A release note is added as a new file under `doc/release-notes.d/`.
- [x] The description is AI-generated.

Session: session_01G7qCunAkt2LNqFUiSoSBt6

🤖 Generated with [Claude Code](https://claude.com/claude-code)

https://claude.ai/code/session_01G7qCunAkt2LNqFUiSoSBt6
