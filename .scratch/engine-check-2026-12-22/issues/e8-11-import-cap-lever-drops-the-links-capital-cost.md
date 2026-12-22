<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E8-11 (B): the import-cap lever leaves an extendable import link's capital cost out of the compared cost

Status: needs-triage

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
