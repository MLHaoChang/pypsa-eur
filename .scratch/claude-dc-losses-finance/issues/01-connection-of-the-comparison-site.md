# 01: The comparison site's connection counts links that are not there

Status: ready-for-agent
Type: bug

Found by GK finance and GK A2 in the review of #3692. Both parts are older than that change.

## What is wrong

1. `_import_capacity` (`services/results/finance_case.py`) adds up every import Link in service, also one the owner
   builds as part of the investment. The comparison site "without the owner's assets" then has more connection than it
   would have: too little load is shed, and the saving is too low. The error is always in that direction.
2. A Link or transformer between the meter and a load that is too narrow for that load is not checked. The comparison
   site then receives energy it could not carry, and nothing on the page says so.

## What to build

- Leave out the import Links the owner builds, with the test `_efficiency_in_period` already has (`owned`, less
  `_uncosted_meter_links`). Share it; do not write it twice. When only such Links lead to the site, the case is refused
  with a reason, as for the lossy ones.
- Name a part behind the meter that is too narrow for its load: at least a flag per part. Shedding it needs a rule for
  ways side by side, so it is a second step.
- Both change stored figures: raise the rule version in `network_rules`, only for the sites they touch.

## Acceptance

- A site with one old and one new import Link: the capacity of the comparison site is the old Link's alone, worked by
  hand in the test.
- A site without such a Link keeps its figures and its hash.
- Before/after table of the shipped templates with a finance block.
