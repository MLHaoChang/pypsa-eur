<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E1-54 A ramp limit can land on the wrong generator or link

Status: ready-for-agent (session_01G7qCunu65TwcJf3FSH2pXE), before E1-37 and E1-36
Rank: A proposed, GK A decides
Found by: the builder of E1-37, on master, 2026-12-24; repeated by the coordinator with an own model

PyPSA 1.1.2 with linopy 0.8.0 (our pins): one asset whose size the solve chooses and one with a ramp limit, both generators or both links, are enough. No on/off unit is needed. Whether it happens depends only on the order of the list, because the ramp row reads the size of another asset.

Coordinator's repeat, eight hours, three generators: `buy` (100 MW, 50), `steam` (10 MW, 10, ramp 0.1 per hour = 1 MW), `pv` (to size, at most 16 MW).

| Order of the list | Cost | Largest step of `steam` |
|---|---|---|
| steam, buy, pv | 818 | 6 MW, limit broken |
| buy, pv, steam | 1,010 | 1 MW |
| pv, buy, steam | 1,010 | 1 MW |

The builder's own case: 1.6 instead of 1.0 MW per hour, cost 2,590.4 against 2,515.0. So a plan can be too cheap or too dear.

#3259, #3302 and #3333 write their own rows for on/off units with a ramp limit; those units are safe there, every other unit is not.

**Do**
1. A fix of its own on master: every ramp row reads its own asset, for generators, links and every other component with ramp limits, in runs with periods, with rolling windows and with losses too.
2. A check after the solve that no dispatched step is larger than the limit, for every asset with one; if it fails, the run says so instead of showing the plan.
3. Stored plans this can reach (a ramp limit beside an asset to size, same component) read out of date, no others. Engine revision number from the merge lead.
4. All templates before and after, with the names of those that change.

**Tests:** the table above in every order of the list, for generators and for links; one asset with both a ramp limit and a size to choose; a plan without sizing unchanged.
