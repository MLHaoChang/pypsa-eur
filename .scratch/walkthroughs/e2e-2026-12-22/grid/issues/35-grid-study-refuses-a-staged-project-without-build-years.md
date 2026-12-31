# A grid study refuses a staged project with a unit that has a lifetime and no build year

Status: ready-for-agent
Severity: moderate
Rank: B
Review: GK A, GK GridSpine
Area: gridspine (found in the review of #3374; came with claude/batch-1222-96)

## Evidence

The 39-bus grid, periods 2030 and 2040, one unit with a lifetime of 25 years and no build year. The app plans 900 MW for it in every hour. The study sees 0 MW and stops with "The saved project does not balance … gap -900.0 MW". The causes it names don't apply, so the user can't tell what to correct.

## What is wrong

`gridspine/producers/pypsa_nodal.py` asks PyPSA's `get_activity_mask`, which takes the build year 0 as entered. In the app such an asset counts from the first period.

## Wanted

`pypsa_nodal.py` takes the rule of `gridspine/producers/campus.py` (`_active`), with a test on a staged project. After #3374 and the batch have landed.
