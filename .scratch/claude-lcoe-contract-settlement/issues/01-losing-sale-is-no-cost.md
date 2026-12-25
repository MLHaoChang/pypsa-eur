<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 01 · E5-01: a losing PPA or CfD sale is no cost of the plant

Status: ready-for-human; built on this branch. The finance reviewer gave a go on the plan, with conditions; all are met here

Finding: `.scratch/engine-check-2026-12-22/issues/e5-01-*.md` on `claude/engine-check-e5-economics`.

## Reproduced on master 5e64adbec8

The hybrid plant's cash, with the contract tenor removed, written three ways. NPV is 442,850.83 EUR each time.

| How the PPA is written | LCOE before, EUR/MWh | after |
|---|---|---|
| one difference line | 95.68 | 86.22 |
| physical delivery | 86.22 | 86.22 |
| price leg and market leg | 137.49 | 86.22 |

## Rule

1. A line that settles output the owner **sells** is revenue in every year, also one it loses. `_asset_costs` skips it. That is a PPA's energy line when the owner is the seller, and a CfD's difference line when the owner is the generator.
2. Everything else stays a cost: a PPA the owner buys under, the sleeving fee, a lease, an energy service fee.
3. The adapter marks the line from the contract's parties (`TemplateLine.sale`). The stream does not tell (a bought PPA has the same one), nor does the sign (a losing sale is negative too).
4. The lifecycle cost copied the old rule, so it had the same fault. It follows the new one.
5. Cash, NPV, IRR, solve-for-PPA and the energy in the denominator do not change.
6. A stored case reads out of date when the project has a PPA or a CfD (`case_rules: {"lcoe": 1}`, one part for all the rules of the app, in the assumptions digest). Every other stored case keeps its key.

## Before and after, the nine templates as shipped

Each template was solved once. "Before" is the same case without the mark. NPV and IRR are equal to the last digit in all nine.

| Template | LCOE nominal, before → after | LCOE real, before → after | Lifecycle cost, MEUR, before → after |
|---|---|---|---|
| `eh_ipp_hybrid` | **91.24 → 87.67** | **74.70 → 71.77** | **167.861 → 159.798** |
| `eh_datacenter` | 110.01, same | 95.92, same | 73.628, same |
| `eh_datacenter_staged` | 74.08, same | 64.00, same | 8.554, same |
| `eh_microgrid` | 18.71, same | 16.32, same | 8.251, same |
| `eh_microgrid_staged` | 56.16, same | 47.52, same | 29.923, same |
| `eh_h2_hub` | 11.32, same | 9.87, same | 68.800, same |
| `eh_h2_hub_staged` | 8.82, same | 7.48, same | 81.412, same |
| `eh_ammonia_staged` | 7.74, same | 6.55, same | 48.883, same |
| `eh_concentrator_staged` | 0.69, same | 0.59, same | 52.935, same |

The finding expects 87.77 for the hybrid plant. The missing 0.105 is its network charge: the comparison site has the same line at 0, so the charge is taken as a saving instead of a cost. That is ticket 02's fault, and 02 gives 87.77.

## For the reviewer

- An export line that is negative over a whole year still counts as a cost. No template has one. Filed as ticket 05.
- A sale the comparison site also has is netted, as before.
