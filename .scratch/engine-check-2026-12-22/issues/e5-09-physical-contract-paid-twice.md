<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E5-09 · B · A plant that sells on a physical contract and to the market is paid twice, and the report does not say so

Status: needs-triage

**Wrong.** A new contract is `physical` by default. If the site sells its output on one and also has an export price, every MWh earns the market price and the contracted share earns the contract price as well.

| `eh_ipp_hybrid` | NPV, EUR | IRR |
|---|---|---|
| as shipped (financial contracts) | 12 888 499 | 7.99 % |
| the same contracts set to `physical` | 65 210 527 | 12.55 % |

**Known.** The check before a run warns (`commercial.ppa_export_double_count`, `services/commercial/preflight.py:366`), and the choice to warn and not refuse is recorded (`docs/agents/review-gk-b.md:101`). **Left open:**

1. The warning does not reach the case, its flags or the report. The only trace is the high figure.
2. The warning offers three ways out. One, "let the PPA change dispatch", cannot work: the warning appears only when the site is the seller, and then the solve refuses such a contract (`lp_bindings.py:2110`, "only the buyer case changes dispatch").
3. A baseload contract gets the warning too, but it is settled against the market price and pays nothing twice.
4. A market-plus-premium contract cannot be `financial`, so a plant that exports has no right way to enter one.

**Owner's choice.** What should the investment case do when energy is paid twice?

1. (Recommended) Refuse the case and name the contract and the cure (settle as financial). A figure five times too high is worse than none.
2. Show the figure with a red note beside the headline and in the report.
3. Take the contracted MWh out of the market sales, so a physical contract replaces them.

## Plan (22 December). Built, but not merged before the owner's answer

**Checked against the critic's points.**

- The present warning is too broad, as the critic says. It also fires for `as_consumed_btm` (paid only for energy that is not exported), for baseload (settled against the market), and when nothing is exported.
- "Settle as financial" fits only a fixed-price pay-as-produced contract with a reference price. A sleeved contract and a market-plus-premium one cannot be financial (`models/commercial.py`, `_settlement_rules`).
- It is also wrong when part of the output is used on site. The financial form takes the reference price off every contracted MWh. The part used on site never earned that price in the market; it saved the import price. The form's own comment says it is "for a site that sells it while its export earns the reference price on every MWh".

**Rule.** Refuse the case only when the run shows contracted MWh that were also exported and paid by the market.

- Per hour: the contracted plants' part of the export, by the rule `as_consumed_btm` already uses (export × plant output ÷ all site generation, at most the plant's output), times the contract's share.
- Counted only for a physical pay-as-produced or sleeved contract with the site as the seller, and only when the export earns a price.
- More than 1 MWh in a year: the case is refused with `ppa_paid_twice:<contract>`. The message names the contract, the MWh and the cure.

| Contract | Cure named |
|---|---|
| Fixed price, pay as produced, nothing used on site | Settle as financial, against the export price |
| Fixed price, pay as produced, part used on site | None in the app yet |
| Sleeved, or market plus premium | None in the app yet |

**Changes.** The hourly count in `contracts.py`, next to the rule it shares; the refusal where the case is built, so the report, the workbook and the business case follow; the same condition and the same words in the check before the run (`preflight.py`), which can only warn there, because it does not know the export yet. The advice "let the PPA change dispatch" goes.

**Filed for later.** Option 3: contracted MWh replace the market sales. This gives sleeved and premium contracts a right way in. It touches the solve, since the plant then sees the contract price and not the market price.

**Tests, red first.** The table above: refused. Shipped template: as before. `as_consumed_btm`, baseload, no export, no export price, the site as the buyer: not refused. Half the output exported: the count by hand. Each cure text only where the cure works.

**Stored cases.** A stored report with such a contract reads out of date through the rule `contract_paid_twice` (mechanism in E5-08's plan).

**Risk.** A user with a sleeved or premium contract on an exporting plant gets no investment case until option 3 is built. The owner should know this before saying yes.

## Finance ruling (22 December), over the plan where they differ

New recommendation to the owner: option 3, with option 1 for what cannot be matched. This replaces the rule above.

1. Per hour, when the case is built: take off min(settled contract MWh, export) × the export price, with its sign, on the contract's own line, so that it ends with the contract. Settled means after share and volume cap; contracts on one plant are summed.
2. My count (share × export) was too low: 124 636 MWh against 128 506 by min(), of 158 119 contracted. The other 29 613 MWh did not leave in that hour (battery): such a case is refused.
3. Baseload is out. Curtailed MWh are not paid. A note says that the dispatch follows the market.
4. Test whoever receives the export revenue, and include export revenue items in the tariff.

## Plan 2 (22 December, after the ruling). Not merged before the owner's answer

Built on `claude/contract-lines` (E5-08, E5-10), whose two-part line carries it.

**Rule.** The site sells its output on a physical contract and also exports at a price. Per hour:

`replaced = min(settled contract MWh, export MWh) × export price of that hour`, with the price's sign.

- Settled is after the share and the volume cap; contracts on one plant are added up.
- The amount comes off the contract's own line as its market part. It grows with the market from the base year and ends with the contract. After that the plant earns the market price again.
- Market plus premium: taken off in each yearly settlement, with the market price of that year.

**Refused.** Contract MWh above the export of the same hour went into a battery or were used on site. The case cannot say what they earned. More than 1 MWh a year: `ppa_not_matched:<contract>:<MWh>`, in words: "Contract <id> sells <x> MWh that did not leave the site in the same hour." On the shipped plant with physical contracts this is 29 613 of 158 119 MWh, so that case is refused.

**Left alone.** Baseload (settled against the market), `as_consumed_btm` (paid only for energy not exported), financial contracts, contracts the site buys under, plants without an export price, curtailed energy.

**Changes.**

1. `services/results/billing.py`: the hourly count beside `market_premium_years`, on the same settlement inputs. The export price is what the bill pays: the price series plus the tariff's export items.
2. `finance_case.py`: the market part on the contract's line, for whoever receives the export revenue. If that is not the contract's seller, nothing is paid twice to one party and nothing comes off.
3. `preflight.py`: the warning only for contracts this rule touches; its wrong advice goes. New words: "The case counts the contract price for this energy, not the market price as well. The optimisation still follows the market price."
4. `case_rules`: `contract_paid_twice`.

**Open point for the reviewer.** Two contracts on one plant can settle more than the export in an hour. Proposed: share the export between them by their settled MWh.

**Tests, red first.** One hour by hand; negative export price; volume cap; two contracts on one plant; the contract ends in year 10 and the market price returns in year 11; the export revenue goes to another party; a tariff with an export item; battery case refused with 29 613 MWh; the same plant sold on a physical and on a financial contract with all output exported gives the same cash in every year.

**Size.** 500 to 700 lines.
