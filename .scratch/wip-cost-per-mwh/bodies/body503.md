## Changes proposed in this Pull Request

E5-03 of the engine check; owner decision FUEL-RATE-1 of 23 December: "the fuel rate applies to every carrier that burns fuel or uses hydrogen, with an optional fuel share".

**This branch contains the change for E5-19 and #3146, which merge first.**

A generator's whole running cost grew at the operating-cost rate, so the growth rate typed for fuel did nothing to a plant that burns fuel. Now its running cost is two lines in the case, one for fuel at the fuel rate and one for the rest at the operating-cost rate.

- **What counts as fuel.** With a fuel curve: what the curve burns, including at no load. Without one: all of the cost per MWh, or the fuel share typed for that generator in the finance inputs. The case says when the 100 % is assumed.
- **What never does.** Maintenance per running hour, and start and stop costs.
- **Which carriers.** One explicit list in `services/results/fuel_growth.py`: fossil fuels, biomass, nuclear, hydrogen, ammonia and methanol. A carrier on neither list keeps the operating-cost rate, and the case names it.
- **Links** (a gas CHP or a fuel cell on a fuel bus) are not split: their fuel already has its own line where it is bought.
- **The comparison site** splits the same way, also for plants of other owners.
- **No fuel rate typed:** the operating cash is "not established" and names the line, as for every other class.
- **The dispatch** is solved at today's cost in every year. The case says so.
- The solve's CO2 price is not in the fuel line; a test holds that.

A stored case with a site connection or value flows reads out of date, also one without a fuel-burning generator: only the build of the case can tell. It is not rewritten.

### Left out

- Contract lines keep their own indexation.
- A fuel share typed for a generator that cannot use it is named in the case, not refused.
- The assumed share and the note on the dispatch stand in the notes of the case and beside the rates, not on the line itself.

## The nine templates

As shipped, every template grows all its costs at 2 %, so **no figure moves**: NPV, IRR, LCOE, LCOS and the solve's total cost are identical in all nine before and after.

With the fuel rate set to 5 % and the others left at 2 %, the project NPV after tax becomes:

| Template | Fuel at 2 % | Fuel at 5 % | What the 5 % now reaches |
|---|---|---|---|
| eh_microgrid | 1,653,691 | 3,383,345 | the existing diesels, which the investment runs less |
| eh_microgrid_staged | 25,200,746 | 40,443,999 | the same |
| eh_datacenter | -17,784,675 | -17,784,675 | the gensets, which hardly run |
| eh_datacenter_staged | -6,538,422 | -6,538,422 | the same |
| eh_ipp_hybrid | 12,888,499 | 12,888,499 | nothing: it burns no fuel |
| eh_concentrator_staged | 41,525,668 | 41,525,668 | nothing in the added cash |
| eh_ammonia_staged | 40,952,257 | 66,747,800 | the ammonia bought; it grew at the fuel rate before this change too |
| eh_h2_hub | -1,837,033 | 4,203,455 | the hydrogen the comparison site buys; the same |
| eh_h2_hub_staged | -7,278,711 | 5,245,660 | the same |

The templates were solved before the sizing change of #3116 reached master, before and after on the same base.

## Tests

New: `test_finance_fuel_growth.py` (what counts as fuel, both growth rates over the years, equal rates leave NPV and LCOE as they were, a missing rate, the comparison site, the CO2 price of the solve). The 103 backend test files that touch the finance case ran locally; those that failed at first pass after the fixes. Seventeen faults were put in on purpose. Thirteen were caught at first, and tests were added for three more. One is still not caught: reading the running-cost lines without checking their stream.

## Checklist

- [x] Changes are tested locally and behave as expected.
- [x] Code and workflow changes are documented.
- [x] A release note is added as a new file under `doc/release-notes.d/`.
- [x] AI-generated content is marked.

Session: session_01G7qCuk1cuLb7ZqLowbYGKD

🤖 Generated with [Claude Code](https://claude.com/claude-code)

https://claude.ai/code/session_01G7qCuk1cuLb7ZqLowbYGKD
