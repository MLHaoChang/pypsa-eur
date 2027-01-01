<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E6-27 Capacitor banks and inverters act on the reactive limit only, not on a voltage

Status: ready-for-agent
Rank: A once #3291 is live (a "fails" where the equipment already bought would hold the limit)
Review: GK GridSpine + second pass; GK A2 if sizes or costs change
Blocked by: #3291. The plan goes to GK GridSpine first
Builder: fresh session, with ujS1pzRw's notes
Source: measured in #3291, 24 December 2026

## Problem

The search switches capacitor banks for the reactive limit at the grid connection. It never uses a bank, or free reactive power of the inverters, for a voltage outside its band. So a study can buy a bank, leave it off, and report a voltage that fails.

## Evidence

`eh_datacenter_staged`, 2035, hour 24, one of three site transformers out: the IT bus is at 0.94897 pu against 0.95. The same figure comes from the study's own load flow, solved again.

| Measure | IT bus in the outage |
|---|---|
| Nothing more (UPS inverter gives 1.13 Mvar) | 0.9490 pu |
| UPS inverter gives 1.5 / 2 Mvar | 0.9503 / 0.9520 |
| Bank CAP_33_5M, one of two 2.5 Mvar steps on (already bought, 68,100 EUR) | 0.9530 |
| Both steps on | 0.9571 |
| Site transformers tapped 1.25 % / 2.5 % | 0.9617 / 0.9747 |

Not checked: the other 47 hours below the limit (this one is the worst), and the effect on the other checks.

## To do

1. Order of means for a voltage outside its band, each within its range: free reactive power of the inverters, tap changers under load, banks already bought, then a new asset from the library. A bank that is switched may not break the reactive limit, the upper voltage limit or the harmonic checks.
2. The control strategy the study writes down contains the rule (which bank, at which voltage), so the operator's settings and the check agree.
3. In normal operation and in each judged outage. After an outage, only what acts by itself within the time the check allows.
4. No template is changed to hide the gap.

## Conditions of GK GridSpine (12), 24 December

- The verdict of #3291 is confirmed: 0.94897 pu is below 0.95, the old pass judged 26 of 504 hours. #3291 may land with the "fails".
- Banks and inverters may be set for a voltage, in outage cases too.
- In the normal case the setting still holds the reactive band at the connection.
- Steps used in an outage can be switched in time, or are on before it.
- A bank that no case uses leaves the purchase list and its cost.

## Acceptance

- [ ] The staged data centre holds the band in all 504 hours with one transformer out, with the bank it already buys.
- [ ] A test site where the only cure breaks the reactive limit reads "fails" with both limits named.
- [ ] All nine templates before and after: voltages, equipment, cost, verdicts.
