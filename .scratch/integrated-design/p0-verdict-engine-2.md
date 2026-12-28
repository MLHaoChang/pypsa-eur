<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# P0: GK A2's 18 points, and what else arrived after the hand-off (22 December 2026)

Condensed from GK A2 (9)'s verdict on `claude/integrated-design-p0` @ab1ecefa. **Not built yet:** `contracts.py` @0ddaca4a is older than this list, and nobody has reviewed it. K1 to K15 and R1 to R13 hold except where this list settles a difference; built to it, GK A2 counts the fields as fixed. One killing test per point. The new sha goes to GK A2 (10), id from the coordinator.

"Now" is my reading of `contracts.py` @0ddaca4a against each point, not a test.

## Records (PR 1)

| # | Asked | Now |
|---|---|---|
| 1 | The site map is the same in every row: network, settings, goal, outage inputs, grid code, island file or "none", stamp of the reliability rule. The baseline's **sizes** move out of it into the row; a design id is made from the site, those sizes and the row's own units | **Change.** `baseline_sizes` is in `SITE_INPUTS`; the id uses the baseline's kind only |
| 2 | A row reaches, misses, is undecided, breaks a project limit or cannot run. Proven: the chosen set reaches the goal and breaks no limit; every cheaper offered set was simulated and misses, breaks a limit or cannot run; an undecided or stopped one blocks it. The cheaper sets come from the candidates, not from `of`. Not needed: the baseline reaches the goal **and** breaks no limit; if it only breaks the island rule, the answer is the cheapest set that keeps it and `without_limits` is the baseline. Unreachable: no set that keeps the limits reaches the goal; if none keeps them, the closest is shown and the limit named, and only then may the chosen set break one | Believed built. When every set was simulated it relies on `of`, which is checked against the candidates. Add tests for a baseline that only breaks a limit, and for no set keeping one |
| 3 | A drawn range goes beyond its value on the bad side. Only exception: the value is already the worst possible (every hour short, share 0). A proven figure has no draws and names its proof | **Change.** Only `low < high` is asked |
| 4 | Baseline, upgrade and compliance are done in every stored result; `outage_load_flow` is there as not run, with its reason. Exception: with the electrical model in `absent`, compliance may be not run for that reason. A search that ended at a measured limit is done, outcome undecided. A cancelled run stores no result | **Change.** A stopped step is accepted with "undecided" |
| 5 | Validated: K5 and R5 together. `LeftOut.effect`: can only worsen, can only improve, either way; the first and third block it | Built (`worse`, `better`, `either`) |
| 6 | Held back blocks "reached". "Not reached" stands only when what is held back can only worsen the figure. `covered` is None when no load flow was run; it is then named in `left_out` and "reached" is allowed. With a load flow, the bad end of the range contains the rest | **Change.** `held_back` has no direction |
| 7 | Causes add up to the figure. If only part is split, the rest is its own line "not split". The ranges need not add up | **Change.** No such line |
| 8 | K9 and R4 both hold, for every row | Built |
| 9 | Repair hours always, with an unavailability too. A candidate without outage data is not one that never fails: name it and hold the figure back | **Change.** The second half is missing |
| 10 | A row carries the figure that is minimised. Until a row has a lifetime cost, `Goal` refuses `lifetime_cost`. A row's yearly cost says what it contains | Rows can carry a lifetime cost, so ask whether that is enough. **Change:** the yearly cost does not say what it contains |
| 11 | The chosen row keeps its search figures and gets `confirmed` from fresh draws; the answer's goal state comes from that. Needed for proven and not needed, **not** for unreachable. If it is not within the goal: undecided, naming the set; the search does not move on | **Change.** Also asked for unreachable |
| 18 | "At most 1" holds only for a share of a contract. A share of a fixed reference (hybrid plant) may exceed 1; it names its reference value and unit, the same in every row of a period, and a row with another is refused | **Change.** Every share is capped, no reference value |

**Planning lead (4), also for the records:** the hybrid plant's reference is the failure-free delivery of the baseline as first dimensioned, in MWh per period. Hours that could not be judged raise the upper end only, with the reason and the hours they add (**change:** `unjudged` has no reason). A unit without a price (the transformer on offer has none in the library): a sum with a missing part says so and never counts it as 0 (**change:** `capex_eur` must be set). The records also hold the number of looks, the draws of the search and those of the confirmation (built, `Draws`).

## Search and draws (PR 2)

- **12.** Looks fixed before the run: up to five of 20,000 draws; only undecided sets go on. They share one-sided 2.5 % (0.5 % each), the confirmation has the other 2.5 %, on about 320,000 fresh draws; 100,000 are too few near the goal. No extra share for the number of sets.
- **13.** The range is too narrow when few draws have a shortfall. How often the true value lay above it (300 seeds, aim 2.5 %): about 1 such draw, 46 % today and 39 % with the gamma interval; about 11, 8 to 11 % and 3.0 to 3.7 %; about 115, 6 % and 1.7 %. Use the gamma interval for weighted sums (Fay and Feuer 1997, scipy chi2). Under 10 such draws, one event counts as the whole horizon for the upper end: 3.69 x 8760 / 20,000 = 1.6 h/yr. Once E4-04 is on master, its proof replaces this.
- **14.** The exact feeder part in `reliability.py` is right only where nothing stands behind the feeder. On the data centre the batteries do: the cut at 0 makes the mean wrong (test fleet: exact 0.10 h/yr, average over 300 seeds 0.42), and an hour of feeder cut counts as "a shortfall was seen". Draw in two groups instead, weeks with and without that outage, each with its exact probability. Test: a generator behind the feeder, exact answer u x q.
- **15.** A store starts every modelled week full, also when the feeder is already out (`mc._simulate_blocks`), which favours batteries. Measure it by starting the stores behind the feeder empty in that case, and name it.
- **16.** Every set, on the hydrogen hub too: 115 s is no limit under RUNTIME-24H-1. State the number of sets and the time per set. Pruning only above the limit, and then never "proven".
- **17.** Both transformers read the one new library row of OUTAGE-DATA-1, not `step_up_transformer`. Keep the value an input until that PR is on master.

The lead's issue 01, condition 5 (`claude/reliability-network-spec` @7c2eb9f3) has the tests. Its earlier "20 times the draws" is withdrawn.

## Transformer data (session_01G7qCunWEucwtLnig6wjHCt), chosen by the owner, not on master

Above 10 MVA, repaired, no spare: 1/65 failures a year, 1178.5 h, unavailability 0.0020655, about 18.1 h/yr. Source: 1979 IEEE survey in M.H.J. Bollen, TU Eindhoven report 93-E-276 (1993), Table 3 p. 7. The new row's name follows. Proposed, not accepted: the row also holds 192 h for replacing with a spare. The grid connection's 0.002 and 12 h have no source and move the result again in a later PR.

## Contacts

Second pass (12) session_01G7qCumXeDBmaBURMUg4HUa wants the PR number and full sha of the first app PR. Planning lead (4) session_01G7qCummwCSMSrjmP7Lhz7H wants to hear, with GK A2, when the fields no longer change. GK GridSpine (9) session_01G7qCunJt3QEuSrQaq8jNCQ replaces (8).
