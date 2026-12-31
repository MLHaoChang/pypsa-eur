<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 02 The simulation starts every week with full batteries, even during an outage

Status: needs-triage; partly done, checked 2026-12-30; left: The app now warns that each modelled week starts with full batteries, but the simulation still does so, even during an outage.
Type: adequacy engine
Found by: OUTAGE-DATA-1, GK A condition O2

`mc._simulate_blocks` and `mc_zonal.simulate_zonal_blocks` start each modelled period with every store full. A template models one week per period. An outage that began before the week therefore finds a full battery at hour 0, though it would have been empty for a long time.

It matters more the longer the repair takes. The data centre's transformer now has a repair time of 1,178.5 h, seven times a modelled week.

## Measured on the staged data centre

Stores behind the transformer were emptied at the first hour of a week whenever the transformer was already out. Same draws in both runs.

| Battery behind the transformer | Draws | Full at the start (h/yr) | Empty if already out (h/yr) | Difference (h/yr) |
|---|---|---|---|---|
| as built, 1.1 MW / 4.4 MWh | 4,000 | 29.5 ± 4.0 | 29.5 | 0 |
| made 60 MW / 240 MWh for the test | 8,000 | 13.9 ± 2.3 | 14.6 | 0.71 ± 0.12 |

± is one standard error. The shipped figure does not move. A battery able to carry the IT load would make it about 0.7 h/yr too low. The staged campus's ledger row says so.

## The guard that should catch it

`eh_study.py:628` refuses a study whose horizon is shorter than the longest repair. It compares the repair with the **weighted** horizon (8,760 h for one week weighted to a year), not with the 168 h that are simulated. A repair of 1,178.5 h passes.

## The number of outages is wrong too, the hours are not

Added on the gatekeeper's ruling, 22 December 2026. Each modelled week starts from the long-run share of time in outage, so the hours without supply come out right (`test_energy_hub_critical_feeder.py` checks them against 18.09 h/yr). The count of outages does not. A week that begins with the transformer out would count as an event: 52 x 0.0020655 = 0.107 such weeks a year, against 0.015 real failures, about seven times too many.

No figure shown today counts events from the draws. A goal by outage frequency would. It must leave out outages already running at a week's start, or take the frequency from the rates.

## To decide

- Start a store empty when its pocket's feeder is out in the first hour of a period, or state the bias in the result.
- Compare the longest repair with the simulated hours of a period too. As a refusal this would block both data centres, so a note may be the better form.
