# functions.tsv against master afd1f0c6 (31 December 2026, page lead)

The list was read on master 87926ac9. Since then 385 commits landed (batches 77 to 83). Compared by: every evidence path, the 28 new release notes, new routes, new assistant tools, new page files.

## Corrected

- 54 rows: line numbers of the evidence moved with their files (mapped line by line; no cited line was rewritten).
- B04: path is `pages/modelHorizonModel.ts`; its inputs now say that weekly and monthly steps weigh their real hours.
- F60: path is `layout/NewProjectWizard.tsx`.
- N09, N10, N11, N15: evidence filled, they are on master now.
- No evidence file was deleted. No new route and no new assistant tool landed.

## Added (N16 to N24, all on master; step, section and both packages are in the row)

| Id | Function | Page task |
|---|---|---|
| N16 | Study steps "Load and load-side BESS" and "Reliability (RAM)": done, does not apply, out of date | 52, 63 |
| N17 | A reliability loop that cannot start because feeders alone miss the goal | 55, 64 |
| N18 | Progress of the outage draws, Abort during the draws | 52, 63 |
| N19 | Result names loads and supplies the study left out or refused | 55, 64 |
| N20 | Result says when a fixed-size plan runs without its island reserves | 55, 64 |
| N21 | Unit without a lifetime: assumed years named, real lifetime asked | 48, 60 |
| N22 | Rare outages: "several units at once", range from few short years | 55, 64 |
| N23 | Result says when the storage level does not settle | 55, 64 |
| N24 | The four reliability marks, the same on every page | 53, 55, 64 |

N16 to N23 are states and notes that must never be hidden (design-rules, "Never hidden"); the new result and check pages need a place and a test for each. The list now has 505 rows.

## Not on master yet: add when they land

Fuel tank, the check of issue 50 (#3594), switchboard sections, the example sites (map part 1), issue 46 (#3583). Compare once more before tasks 45 to 65 start.

## For the planning lead

N17, N18, N19, N22 and N23 belong to B5 a (task 29), N16 to B1 (task 28), N21 to B3 (task 34): not yet listed in those task files.
