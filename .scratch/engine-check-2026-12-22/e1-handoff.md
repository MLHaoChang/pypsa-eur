<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E1 handoff: what the sizing solve passes on

Checked at `5e64adbec8`. "Rebuilt" means worked out from the solved network by `repro/e1b/rebuild_cash.py`, which imports no
settlement or finance code. Scripts: `repro/e1b/` (`run.sh` solves a case of `variants.py`). Code paths are under `pypsa-gui/backend/`.

**Result.** The first-year operating cash is passed on right on all nine templates. The faults are in what the investment case
charges and compares: 4 A, 1 B, 1 D.

| No. | Rank | In one line |
|---|---|---|
| E1-14 | A, owner choice | The case buys plant the site already has; the hydrogen hub's NPV is -1.8 m instead of +6.4 m EUR |
| E1-15 | A, owner choice | The CO2 price of Solver Settings is missing in the case |
| E1-16 | A, owner choice | The comparison site must meet the project's climate target: NPV 154 m instead of 2.0 m EUR |
| E1-17 | A, owner choice | The clean energy share counts hydrogen as power: 86.2 % instead of 95.7 % |
| E1-18 | B | The grid model's load rating leaves out load growth |
| E1-19 | D | With a reserve product a battery runs both ways at once |

Also seen and already on file: a physical contract beside the export price is paid twice (E5-09), start costs are not weighted (E5-06),
the demand charge of one modelled week (E1-07).

## Solve to finance

Energy bill, export, wholesale import, contracts, fixed and operating cost, and MWh per asset, in every period.

| Template | Largest difference | Some of the figures, EUR a year |
|---|---|---|
| `eh_h2_hub` | below 0.01 EUR | bill 251 649, fixed 1 511 113, operating 1 038 540 |
| `eh_h2_hub_staged`, 3 periods | below 0.01 EUR | |
| `eh_microgrid` | below 0.01 EUR | fixed 5 429, operating 2 749 340 |
| `eh_microgrid_staged`, 3 periods | below 0.01 EUR | |
| `eh_ipp_hybrid` | below 0.01 EUR | export 16 453 689, contracts -376 700, import 33 676 |
| `eh_datacenter` | below 0.01 EUR | bill 9 636 000, operating 37 538 332 |
| `eh_datacenter_staged`, `eh_concentrator_staged`, `eh_ammonia_staged`, 3 periods each | below 0.01 EUR | |

## Contracts and changed inputs

| Case | By hand | Finance | Result |
|---|---|---|---|
| Purchase contract at 40 EUR/MWh, 2 % a year, in the dispatch | 11 146 507 EUR | same | equal |
| Market plus premium, floor, cap and a yearly volume limit | 4 161 037 EUR | same | equal |
| Fixed volume, 20 MW, 2 % a year | -1 252 177 EUR | same | equal |
| Connection fee, 3.184 MW x 50 EUR/kW | 159 219 EUR | same | equal |
| Demand charge, one month modelled | 1 951 EUR | in the bill line | equal in sum |
| Reserve income, hours x price x MW | 7 148 780 EUR | same | equal; the objective's change of 5 476 233 EUR is explained to the euro |
| Fuel curve: fuel, no-load, running hours, starts | 2 271 267 EUR | same | equal, with starts unweighted (E5-06) |
| Load growth 1.0, 1.2, 1.5 | | | equal in all periods |
| Unserved energy, 60 707 MWh | | not a cash cost, and flagged | right |
| One line lost (N-1), two lines of 9.33 and 4.67 MW, limit 10 | 10 MW cheap, 4 MW dear | same | equal: 4 380 000 EUR |
| One unit lost (commitment) | headroom of the others above each loss, every hour | | right, smallest margin 1.03 MW; never binding |

Only a fixed-price purchase contract on plant on site enters the solve. The others are refused there with a reason or settled after it.

## Solve to reliability and to the campus study

Three networks (microgrid, hydrogen hub, hybrid plant): ratings, hourly power, energy and hour weights are equal, assets left out are
named, unit and storage sizes reach the reliability study unchanged, and the hourly residual load agrees to 0 MW, with load growth too.
Exception: E1-18.

## Choices for the owner

1. **E1-14.** (a) Charge only the size added to the start size (recommended: it matches the comparison site). (b) Take the start size
   out of the comparison when it has a price. With (a) the template needs no edit.
2. **E1-15.** (a) Book the CO2 price of the solve on both sides of the case (recommended). (b) Keep it out and say so beside the NPV.
3. **E1-16.** (a) Leave the CO2 limit, renewable share and clean energy share out of the comparison and name them (recommended).
   (b) Keep them, for a site where the law applies either way, and word the note with the true cause.
4. **E1-17.** (a) Count the power into the electrolyser (recommended: hourly matching is about electricity used). (b) Keep
   delivered hydrogen and say so beside the share. (a) changes sizes where a target is set.

## Not checked

- Reserve income in a staged plan; a downward or symmetric product.
- The one-unit-lost rows where they bind; the line-loss solve with transformers or in a staged plan.
- The clean energy share with an export, an off-site contract or a grid share.
- The campus study and reliability inputs of the other templates, and the distortion verdict under E1-18.
- Capital cost, tax, debt and later years (E5's part). E1-15 was not run on a staged plan with one price per period.
- Nothing was looked at in the browser; "who sees it" comes from the code.
