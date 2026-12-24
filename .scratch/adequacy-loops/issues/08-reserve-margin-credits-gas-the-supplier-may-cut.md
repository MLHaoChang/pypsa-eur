# The reserve margin credits gas that the supplier may cut

Status: ready-for-agent
Rank: B
Found by: GK A2 on #3390 (comment 8040999205)

The sizing loops count machines whose gas the supplier may cut as nothing (GAS-CONTRACT-1), but the solve still
gives them full credit in the reserve margin and buys them.

## Example

100 MW load, 60 MW diesel in place, new gas at 400 EUR/MW and new diesel at 600 EUR/MW, up to 1,000 MW each,
contract "yes", goal 2,200 h a year. The margin loop raises the margin to its limit of 500 %, is 8,760 h short every
time and ends with "unreachable". New diesel would reach the goal.

## What to build

- The reserve margin gives no credit to machines on gas whose bus says "yes" (`gas_supply_can_be_cut`).
- The margin loop then buys the diesel in the example and ends with "met".
- The preflight's largest possible margin leaves such machines out too.
- Changes the size of designs with such a contract: mark older results as out of date.

Until then both loops say so when they end without a plan (`gas_line.not_counted_in_a_loop`).
