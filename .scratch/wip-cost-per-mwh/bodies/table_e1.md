### The nine templates, before and after E1-06, E1-07 and E1-08 together

Solved on master 04f8f323 and with the three fixes merged. The solve's total cost, the whole investment case, the economics and the bill are identical for all nine, and none of the three rules marks a template as out of date.

**One figure moves (E1-08):** in the staged concentrator, the energy hub study divides its cost by 574,689 MWh instead of 495,849 MWh, because the 3 MW `site_services` load, typed as one number, was not counted before. The same cost then gives a cost per MWh about 14 % lower (without unserved energy). In the other eight this energy is unchanged.

| Template | Solve's total cost, before = after | NPV at the WACC, before = after |
|---|---|---|
| eh_ammonia_staged | 124,581,903 | 40,124,493 |
| eh_concentrator_staged | 180,024,568 | 38,803,433 |
| eh_datacenter | 49,051,406 | -17,784,675 |
| eh_datacenter_staged | 470,375,611 | -6,553,093 |
| eh_h2_hub | 6,459,340 | -3,409,119 |
| eh_h2_hub_staged | 119,132,694 | -9,963,474 |
| eh_ipp_hybrid | -14,606,647 | 8,810,161 |
| eh_microgrid | 3,363,291 | 1,653,691 |
| eh_microgrid_staged | 33,953,133 | 25,405,494 |

Why the solves stay the same: no template has a CO2 price together with an hourly efficiency, a monthly demand charge on a part of the year, or a load growth. The three faults reach only projects where a user adds one of these.
