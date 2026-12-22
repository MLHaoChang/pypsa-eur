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
