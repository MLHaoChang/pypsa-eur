<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Study cost and cost per MWh served: one definition

Status: approved. GK A's GO is under Comments; the owner's answers (2026-12-22) are below. Figures from master 5e7e3d97.

## Owner decisions, 2026-12-22

- **STUDY-LCOE-1**: cost and energy are discounted the same way (present value ÷ present value).
- **STUDY-LCOE-2**: on a site that also delivers a product (hydrogen, ammonia, concentrate), the cost per MWh served is left out, with the reason. The cost per kg or tonne stays where the study has one. This replaces the † figures below. Built as: any Load that is not electrical and asks for something.
- **STUDY-LCOE-3**: a site that also supplies heat is treated the same: the cost per MWh served is left out, and the reason names heat.
- **BC-LCOE-1**: the business case LCOE divides by the energy the investment adds, and is "not established" when it adds almost none. PR 2 (GK B), not built here.

## Definition

One weight per snapshot, the one the solve charged:
`W(t) = snapshot weighting(t) × F(period)`. `F` is the period weight the LP used: the solve's own stamp (`assumptions.solve_discount`: present value at the period's start × its years) when auto-discount ran, else the network's `investment_period_weightings.objective`; 1 on a single period. Costs use the `objective` snapshot column, energy the `generators` column.

| Term | Definition |
| --- | --- |
| Study cost | LP objective less the shed cost, with the shed cost on `W`, exactly as the LP charged it |
| Cost per MWh served | Study cost ÷ served electricity on `W` (present value ÷ present value). Left out on a site that also delivers a product (STUDY-LCOE-2) |
| Served electricity | Electrical loads' demand less those loads' own shed, per snapshot. Fixed and series loads both count; hydrogen, ammonia, heat and tonnes do not |
| Energy shown as energy (buy-in, shortfall) | MWh over the horizon: snapshot weighting × **years**, never discounted |

Existing plant's fixed cost is outside the LP objective, so outside the study cost, as today. A product's own shortfall penalty stays in the cost, as today.

## What each shipped template shows

Study run in process with `apply_pack, ens_solve, assemble`, no edits. EUR/MWh. The study cost itself does not change on any unedited template (nothing is shed).

| Template | Study cost, m EUR | Before | **Proposed** | Undiscounted ÷ undiscounted | Discounted cost ÷ undiscounted MWh |
| --- | --- | --- | --- | --- | --- |
| eh_datacenter | 49.4 | 118.6 | 118.6 | 118.6 | 118.6 |
| eh_microgrid | 3.5 | 62.8 | 62.8 | 62.8 | 62.8 |
| eh_h2_hub | 7.6 | 21.8 | 21.8 † | 21.8 | 21.8 |
| eh_datacenter_staged | 420.3 | 500.6 | 105.2 | 105.6 | 70.1 |
| eh_microgrid_staged | 35.5 | 181.9 | 41.0 | 41.1 | 28.7 |
| eh_site | 78.1 | 379.6 | 82.9 | 82.5 | 56.8 |
| eh_h2_hub_staged | 120.3 | 79.6 | 26.7 † | 30.0 | 19.2 |
| eh_ammonia_staged | 115.7 | 71.7 | 25.7 † | 30.0 | 18.4 |
| eh_concentrator_staged | 174.6 | 352.0 (divides by tonnes) | 514.8 † | 524.5 | 369.0 |
| eh_ipp_hybrid | none | none: the study refuses it (VoLL is 0) | none | none | none |

† These sites also sell a product, whose cost is in the numerator: left out since STUDY-LCOE-2. The figures record what the division would give.

The last column is what the audits (56.8, about 70) called correct. It is not: all six staged templates discount the cost at 7 %, so it divides a discounted cost by undiscounted energy. The GridSpine review's 75.9 came from a solve without the discount, where both bases agree.

## Findings, reproduced on master

| Finding | Reproduced | Verdict |
| --- | --- | --- |
| h2 09 | `eh_h2_hub_staged`, electrolyser 10 MW: cost −3,725,652,222 EUR, −2,466 EUR/MWh. The capture takes off 10,843.6 m EUR of shed cost; the LP charged 7,061.4 m | Plain error. Correct cost: 56,560,370 EUR |
| h2 10 | `eh_h2_hub`, electrolyser 10 MW: 159,432 of 219,000 MWh H2 unmet, study done, cost 7.6 → 4.4 m EUR, 21.8 → 12.6 EUR/MWh | The arithmetic is right; the shortfall is not said. Needs a review finding |
| h2 11, dc-guided 04, microgrid 08, GridSpine 05 | Table above; ammonia buy-in 58,067 MWh instead of about 580,670 | Plain error (years left out) |
| dc-expert 26 | 74.08 EUR/MWh; 1,618 over new plant only; existing PV × 2 gives 37.9 with the NPV unchanged | **A different defect**, in the finance engine: see below |
| New: trade-off front | `adequacy/front.py` `_objective_years` divides the discounted cost by the restored weights (18 y, not 12.90): about 23.4 instead of 32.6 m EUR/yr on `eh_datacenter_staged`. `_period_shadow_factor` reads the same weights for the CO2 price. Read from code; test to follow | Same cause, same fix |

**dc-expert 26.** The numerator is the investment's value over the site-today baseline; the denominator is all the owner's generation, kept PV included. The added generation is about zero here (2027: 3,190 MWh of owner genset output with and without the investment), so on a like-for-like basis there is no meaningful LCOE. GK B area, own PR.

## Plan

**PR 1 (GK A).** `period_utils`/`assumptions`: one helper for `W`. Readers moved to it: `report.cost_before_shortfall` (study, levers, redundancy, frontier, loops, Results Summary), `eh_report.served_energy_mwh_from_network`, `front._objective_years` and `_period_shadow_factor`. `eh_report._weighted_energy` moves to `period_utils.snapshot_weights`. The eh_review finding for unmet product. Wording of `study_cost_per_mwh` in `figure_words.json`. Release note with the table.

Failing tests first, each with a literal: shed on a discounted two-period network (cost), served energy with a fixed, a series and a hydrogen load (MWh), buy-in energy over 3 + 5 + 10 years, front annual cost, unmet-hydrogen finding, and the staged templates' figures above.

**PR 2 (GK B).** dc-expert 26, by BC-LCOE-1.

## Questions for GK A

1. Is `W` right for both cost and energy, including a network solved before the stamp existed? Proposal: cost not established when it is staged, shed something and has no stamp.
2. Myopic and rolling solves: `n.objective` is the last window's only, so the study cost is wrong there for another reason. Proposal: not established, in PR 1.
3. `frontier` knee compares a discounted cost step with `VoLL ×` undiscounted ENS. Proposal: put the ENS step on `W`, in PR 1.

## Comments

**2026-12-22 · Owner answers, relayed by the coordinator. All option A.**

- **STUDY-LCOE-1:** discount cost and energy the same way (staged data centre 105.2). The owner was told that the earlier 75.9 left out the 7 % discount rate.
- **STUDY-LCOE-2:** on sites that also sell a product, leave "Cost per MWh served" out and say why. Cost per kg or tonne stays where it exists. So the four † rows above show **no figure**, `eh_h2_hub` (21.8 on master) included.
- **BC-LCOE-1 (separate PR):** the business case LCOE divides by the energy the investment adds, and shows "not established" when it adds almost none. NPV and IRR are unchanged.

**2026-12-22 · GK A (66), plan verdict, verbatim.**

> GK A (66): FIX-FIRST-1 study cost and cost per MWh, PR 1 plan: GO with L1–L8. Record this GO verbatim in .scratch/study-cost-lcoe/ under ## Comments (GK A (43)). Owner questions 2 (product cost) and the discounting ones stay with the coordinator; this GO does not decide them.
>
> Q1: yes, W for both cost and energy, i.e. present value ÷ present value, the levelized basis. Without a stamp, though, the problem is not only shed. If the weights the LP charged can't be known, the served-energy denominator is unknown too. So: (i) study cost is "not established" when the solve is staged, shed load and has no stamp. (ii) Cost per MWh is "not established" when it is staged and unstamped, whether or not it shed. Exception: the solve's own record shows auto-discount was off, so the network's investment_period_weightings.objective are what the LP charged. Use that exception only if such a record exists, and cite where it is read.
> Q2: agreed, "not established" for myopic and rolling in PR 1, with a named reason, because n.objective covers only the last window.
> Q3: agreed, put the ENS step on W in PR 1, so the knee compares like with like.
>
> L1 (one helper): W is read from the run being shown, meaning its stamp and its network. It is never read from the current config or the live network. Every reader in your list goes through it: report.cost_before_shortfall, eh_report served energy, front._objective_years, _period_shadow_factor and the frontier ENS. Show with a grep that no reader of investment_period_weightings remains outside the helper, or list each one with why.
> L2 (named reasons): unstamped-staged, myopic and rolling each have one reason text from one helper. Every consumer shows it: Results Summary, report, levers, redundancy, frontier, loops and review. None shows a number or 0 (GK A (60) 5). One test per consumer for one reason.
> L3 (two energy bases, labelled): figure_words says "present value" for cost per MWh (discounted cost over discounted energy), and buy-in and shortfall energy say MWh over the horizon, undiscounted. A test pins both words.
> L4 (single period unchanged): F = 1, so eh_datacenter, eh_microgrid and eh_h2_hub keep master's figures byte for byte. Pin the literals, computed on master.
> L5 (staged literals): pin the table's proposed values for all six staged templates as literals (105.2, 41.0, 82.9, 26.7, 25.7, 514.8), with a hand case that computes PV ÷ PV on a two-period network by hand. Add mutants: discount dropped from the shed only, years dropped from the energy only, and W with snapshot weighting × years instead of F.
> L6 (_period_shadow_factor): the CO2 price figures move. Give their before/after table in the PR body per template, and test them with a literal.
> L7 (h2 09 and 10): a test for the negative-cost case with the correct 56,560,370 EUR. The unmet-product finding names the product, the unmet quantity and its share, and is in eh_review's own words. A test asserts it appears when the shortfall is above zero and is absent at zero.
> L8: tests red on master first, as you listed. mutants.py on the helper and each moved reader, survivors argued (GK A (63) 1). One release-note fragment with the table. SAGC-1: template data only.

**2026-12-24 · What is left of PR 1.** #3249 and #3268 corrected the cost per MWh served and the shed taken off the study cost first, on the same definition. This PR was merged with them and gives way: `eh_report.served_electricity_mwh` is the one served energy, the solve's capture (`lost_load_objective_eur`) the one shed cost, and `eh_report.mark_legacy_report` withholds an older study's costs per unit. `solve_basis` keeps the period weights for the readers they did not reach: the front's yearly cost and CO2 price, the CO2 goal's price, the frontier's knee, bought-in energy, products left short, and no study cost for a solve in parts. The table above is this file's of 2026-12-22; later merges changed the solves, so the figures of a run today differ.
