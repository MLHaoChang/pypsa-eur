<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Study cost and cost per MWh served: one definition

Status: proposed, waiting for GK A and (rows marked **owner**) the owner. Master 5e7e3d97.

## Definition

One weight per snapshot, the one the solve charged:
`W(t) = snapshot weighting(t) × F(period)`. `F` is the period weight the LP used: the solve's own stamp (`assumptions.solve_discount`: present value at the period's start × its years) when auto-discount ran, else the network's `investment_period_weightings.objective`; 1 on a single period. Costs use the `objective` snapshot column, energy the `generators` column.

| Term | Definition |
| --- | --- |
| Study cost | LP objective less the shed cost, with the shed cost on `W`, exactly as the LP charged it |
| Cost per MWh served | Study cost ÷ served electricity on `W` (present value ÷ present value) |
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

† These sites also sell a product, whose cost is in the numerator. See owner question 2.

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

**PR 2 (GK B).** dc-expert 26, after its owner answer.

## Questions for GK A

1. Is `W` right for both cost and energy, including a network solved before the stamp existed? Proposal: cost not established when it is staged, shed something and has no stamp.
2. Myopic and rolling solves: `n.objective` is the last window's only, so the study cost is wrong there for another reason. Proposal: not established, in PR 1.
3. `frontier` knee compares a discounted cost step with `VoLL ×` undiscounted ENS. Proposal: put the ENS step on `W`, in PR 1.
