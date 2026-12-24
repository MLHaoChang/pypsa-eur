## Changes proposed in this Pull Request

E1-46 of the engine check, rank A. A load on a bus named DC, LV, MV, HV or "low voltage" was left out wherever the app counts missing hours, so a site could pass although that load had no supply.

**Shown in a full study** (the small hub of our own tests, target 3 h/yr, 5,000 draws asked for). Only the name of the hub bus changes:

| Carrier of the hub bus | Before | After |
|---|---|---|
| AC | 573 h/yr, fail | 573 h/yr, fail |
| LV | **0 h/yr, pass** | 573 h/yr, fail |
| DC | 0 h/yr (300 draws: inconclusive) | 573 h/yr, fail |

### The rule (GK A2, 24 December 2026)

`services/carrier_kind.py` holds the names once, read without regard to case and blanks, and three questions: which buses are electric supply, which loads are electric demand, and which names the app doesn't know.

- **The bus decides.** A load on an AC bus draws electric power whatever its own carrier says. A load named "data centre" or "industry" there was missing from the hours of unserved energy; it now counts, and so does one named "heat". A load on a hydrogen or heat bus stays out.
- **A load's own carrier counts only where its bus has none or an unknown one**, and only if it names a known energy. The growth factors keep using it, since they group loads by purpose.
- **An unknown bus never makes a target easier.** Behind a Line, a Transformer or a Link tagged as grid import to an electric bus it is electric. (The grid import is our addition to the decision: without it, the import limit was no longer read.) Otherwise its loads count as electric demand, and generators, stores and converters on it don't count as supply. Its unserved energy counts against the limit, but its demand doesn't enlarge the allowance.
- **A bus without a carrier** is electric, as in PyPSA. If all its loads name another energy, such as "heat", neither they nor the units there count, unless a Line, a Transformer or a grid import joins it to an electric bus; the run check then names the bus. With one electric load among them, the bus is electric with all its loads.
- **The run check names it** (up to 20 buses per carrier, then how many more), and says which carrier to set.
- **A battery's own bus** is known and not named: a load there counts, and what is on it is no supply by itself.

It applies to the hours of unserved energy, the certification (Monte Carlo and COPT), stress scenarios and days, the failure ranking, the critical feeders, the storage and backup credit, the limit on unserved energy, the reserve margin and the outage dispatch.

### Plans and studies from before

- Solve rule `electric_by_bus` 1. It asks only about the network and not about the limits: a study adds its own limit, and the hours of unserved energy are counted at the solve.
- `ENGINE_REVISION` 5, shared with #3264 and #3326: the merge lead lands them in one batch. A study is marked only if its network has a bus or a load that reads differently now.

### The nine templates

Every bus and every load of all nine reads as before (`test_no_template_reads_differently`), so no figure moves and no plan reads out of date. All their electric loads have the carrier AC on an AC bus. The site template with its default inputs is the same. A grid campus built from a template goes by the bus and lists each load it leaves out.

### Tests

- New `tests/test_electric_by_bus.py`: every reader gives the same answer for a hub on LV, on DC and with a load named "data centre" as on AC. It also covers the unknown bus alone and behind a Line, a Transformer or a grid import, the battery bus, a bus without a carrier, place names such as "Woodside", and the nine templates.
- 40 trial faults: every one is caught by a test.
- **Run locally on the final head:** the 103 closest test files and three check scripts (`qa_adequacy_studies`, `qa_adequacy_journey`, `qa_eh_reference_design`) all pass.
- **Run locally on the code merged with batch 66, partly before the last small commits:** 375 related test files, of which 373 pass. One failure is fixed here (the two new warnings had no title and no section on the set-up page). The other, `test_openai_project_workflow_live.py`, fails on batch 66 without this PR too; it came in with #3311, whose builder has it.
- **Pre-push check:** run on an earlier head. Types and contracts passed, ruff failed on files of the batch and on the format of four of mine, which are formatted now. Its random-order step did not finish in the time I gave it.
- The full CI test run is the batch's; a cancelled one on this PR is on purpose.

### Not in this PR

- **E1-35, next PR:** the other readers with a list of their own (site peak and hub setup, cost of hydrogen and ammonia, profiles, prices, 3D scene). Until then an unknown carrier or "h2" still counts as electric in the site peak.
- **After that:** the commercial settlement, the mixes and the renewable share. Most voltage names already count as electric in the first and the last.
- **The filter chips on the Lost load page** still show "Dc" as a carrier of its own. The hours on that page are right.
- **This branch contains batch `claude/batch-1222-66`**, because it adds to its solve rules. The diff shrinks to this change when that batch lands. #3315 and #3327 add rules at the same place in `solve_rules.py`: the join keeps every entry.

## Checklist

- [x] I tested my contribution locally and it works as intended.
- [x] Code and workflow changes are sufficiently documented.
- [x] A release note is added under `doc/release-notes.d/`.

Session: session_01G7qCuk1cuLb7ZqLowbYGKD

🤖 Generated with [Claude Code](https://claude.com/claude-code)

https://claude.ai/code/session_01G7qCuk1cuLb7ZqLowbYGKD
