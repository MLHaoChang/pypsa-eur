<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E3-11 The AC power flow of a staged project counts lines and transformers before they are built

Status: ready-for-agent (session_01G7qCunhfVJssgNSWeBDojd), after #3073, #3319, #3330 and batch 23
Rank: B (only by two routes round the refusal; no template hit); GK GridSpine confirms
Found by: second pass (18), run through `run_ac_pf_stage`, 2026-12-24. The same on f33ffe28, 80482d49 and #3319 @a7b26249.

Two buses, 40 MW of load, one line from 2030, one built in 2040. In 2030 the plan puts 40 MW on the old line; the AC power flow puts 20 MW on each. An overload in an early period can stay hidden, and voltages look too good. The same is expected after a branch's lifetime ends (not tried).

**Do**
1. First: which of the five staged templates have a branch with a later build year or a lifetime that ends within the plan, and what the flow shows there today.
2. `services/solver/pf_seed.py` (`run_pf`): one flow per period with only that period's branches, and the same for generators, storage and shunts if they are counted as well. Use the one function for "active in this period" that exists already.
3. Look for the same fault in the N-1 screen, the campus study's import and the exports (MATPOWER, PSS/E, PowerFactory): which period's grid do they write?
4. A solve rule, so that older results read out of date. All five staged templates before and after.

**Answer to 1 (2026-12-24, read from the built networks at 677d0374):** no staged template is hit: 0 lines and 0 transformers in all five. The app refuses the AC flow for staged projects after a solve and from the button. Two ways round it give the wrong 20/20 MW: the run mode "power flow only", and solving staged, then switching staging off and starting the flow.
**Decided (coordinator):** part A now: refuse on every route, judged from the network's own periods. Part B (AC flow per stage for the user's own staged grids) is a later package, for the owner. Point 3 open for the N-1 screen, PSS/E and PowerFactory.
