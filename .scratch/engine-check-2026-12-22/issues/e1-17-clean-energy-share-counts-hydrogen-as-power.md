<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E1-17: The hourly clean energy share counts delivered hydrogen as electricity

Status: ready-for-human
Rank: A

On a site with an electrolyser the share compares clean power with power load plus hydrogen load, in the hour the hydrogen is delivered. The power the electrolyser really draws is not in it.

**Reproduction.** `eh_h2_hub` unchanged. `bash .scratch/engine-check-2026-12-22/repro/e1b/run.sh h2_as_shipped <folder>` and `run.sh cfe <folder>` (least share 97 %), then `cfe_share.py` on both.

| | Engine | Power load plus electrolyser power |
|---|---|---|
| Energy counted, as shipped | 567 928 MWh | 670 987 MWh |
| Share, as shipped | 86.2 % | 95.7 % |
| Share with a least share of 97 % | 97.0 % | 99.4 %, and the plan buys 0 MWh from the grid |

Second route: the site buys 16 777 MWh from the grid as shipped, 2.5 % of the power it uses. A share of 86 % leaves 14 % not clean.

**Who sees it.** The share is in Contracts and revenue, and as a target in Solver Settings, where it sizes the plant. Only sites whose meter covers a load that is not electric; all others are unchanged. The result's notes do not mention hydrogen.

**Line at fault.** `services/results/cfe_score.py` `definition`: `loads` is every load behind the meter, on any bus. `services/solver/cfe_constraint.py` reads the same list.

**Fix and test.** Owner choice, see `e1-handoff.md`. Count the loads on electrical buses plus the power into links that leave them (electrolyser), in the score and the target together. Test: the table above; a site without such links keeps its share.
