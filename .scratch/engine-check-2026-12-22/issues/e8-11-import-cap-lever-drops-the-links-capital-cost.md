<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E8-11 (B): the import-cap lever leaves an extendable import link's capital cost out of the compared cost

Status: done (#3099)

**What is wrong.** For a cap above 0, `services/adequacy/levers.py` `apply_lever_scenario("import_cap")` sets the import link's `p_nom` and `p_nom_max` to the cap and `p_nom_extendable` to False. PyPSA charges no capital cost for a fixed asset, so the connection's annual cost is missing from every option, by cap times unit cost. Larger caps look cheaper than they are.

**Numbers.** `cost_at_target_eur` from `compare_lever_scenarios(kind="import_cap", values=(40, 80))`, against the same network with the link extendable and pinned at the cap:

| cap | shown, EUR/yr | with the link's cost, EUR/yr | missing |
|---|---|---|---|
| 40 MW | 68,328,000 | 70,328,000 | 2,000,000 = 40 x 50,000 |
| 80 MW | 57,816,000 | 61,816,000 | 4,000,000 = 80 x 50,000 |

The step from 40 to 80 MW reads as saving 10,512,000 EUR a year; it saves 8,512,000. A link the user fixed is not affected: its cost is sunk in every option.

**Network of the runs.** Buses `grid` and `site`; a market generator on `grid` at 60 EUR/MWh, an on-site one on `site` at 90 EUR/MWh; a 100 MW load on `site`; link `import` (`eh_role` grid_import, extendable, `p_nom_max` 100 MW, 50,000 EUR/MW a year); 24 hours weighted to a year.

**Possible fix.** For an extendable link, hold the cap by equal bounds and keep `p_nom` as entered, as the sizing loop does since E8-01, or cap `p_nom_max` alone if the cap is a limit and not a size. Which of the two a rung means is a question for the gatekeeper.

## Comments

The gatekeeper's GO (22 December 2026): a rung is a limit, not a size. The link stays extendable with `p_nom_max` at the smaller of the entered maximum and the cap. Conditions:

6. All rungs and the base run have one cost basis: the part already there counts the same way in every rung; test across that boundary.
7. A minimum size above the cap is refused by name. The rung shows the solved size beside the cap when it is smaller.
8. An entered size that is only a start value is not sunk: say how the code tells the two apart.

With a reserve margin, the refusal of an extendable import link shows on the rung with its reason. The "above the current rating" note reads `p_nom_max` for an extendable link.

Built, 22 December 2026. A link the solve sizes stays extendable, `p_nom_max` at the smaller of the entered maximum and the cap, `p_nom` as entered.

- Condition 6: the 0 MW cap keeps the link extendable too, closed by `p_max_pu`. A test runs 0, 40, 60, 80 and 250 MW around an entered 60 MW, against the base.
- Condition 7: a minimum size or a set capacity above the cap refuses that cap by name; the other caps still compare. A link with size limits per period is refused by name, as one cap does not replace them.
- Condition 8: the code does not tell the two apart and need not. PyPSA takes the annual cost of the entered `p_nom` off the objective of every cap and of the base alike, so no difference between them depends on it.

Not covered: a fixed link under a firm agreement with a connection fee. The agreement makes it extendable inside the solve, after the lever set its `p_nom` to the cap, so a capital cost entered on the link itself is taken off at the cap.

The gatekeeper on a fixed link under a firm agreement with a connection fee, GK A2 (10), 22 December 2026: run it on master and on this branch; the same error on both is its own issue, named in the PR body as the exception to condition 6. Run (link entered at 100 MW, 50,000 EUR/MW a year, fee 5,000 EUR/MW a year, caps 0, 40, 80 MW):

| | 0 MW | 40 MW | 80 MW |
|---|---|---|---|
| fixed, PR 1's head (`levers.py` as on master) and this branch | 73,840,000 | 68,528,000 | 58,216,000 |
| counted right | 73,840,000 | 65,528,000 | 57,216,000 |
| extendable, this branch | 73,840,000 | 65,528,000 | 57,216,000 |

Same on both, so its own issue: E8-14.

Changed after the reviews, 22 December 2026:

- A cap of 0 MW is never refused. It closes the link through `p_max_pu` and keeps its size, so no minimum size, set capacity or size limit per period conflicts with it. The size it keeps is still paid for, and the row says so (GK A2 (12)). By hand, with a minimum size of 40 MW: 100 x 90 x 8,760 + 40 x 50,000 = 80,840,000 EUR a year; with the 40 MW entered as already there, 78,840,000.
- Under a firm agreement without a fee, the 0 MW cap was also written as the largest size, below the minimum size, so that solve had no solution. A closed link that the solve sizes now has no limit on its size.
- A cap above the largest size of every link the solve sizes is permitted and has no effect; the row says so. It read "the pack does not permit this plan" before. Beside a fixed link, that link's own size is the limit.
