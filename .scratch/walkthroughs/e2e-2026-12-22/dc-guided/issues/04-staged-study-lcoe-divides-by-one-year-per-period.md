<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Staged study LCOE is several times too high: plan cost over one year of energy per period

Status: needs-triage
Severity: major
Area: E2E 1, data centre, Guided (2026-12-22)

## What happened

`eh_datacenter_staged`, Guided run. `/api/results/eh_study` `tea.lcoe_eur_per_mwh` = 497.41, and the downloaded report prints "Cost per MWh served (study) 497.4 EUR/MWh". The numerator is the discounted plan cost to 2045 (EUR 383.8m); the implied energy is 771,673 MWh, which is one modelled year of each period. Years-weighted demand is about 5.51 TWh (the ENS cap of 5,506.5 MWh at 10 per 10,000). The single-period template is right: 116.10 = 44.4m / 382,438 MWh.

## Cause

`served_energy_mwh_from_network` (`services/adequacy/eh_report.py`) weights by `snapshot_weightings.generators` only, never `investment_period_weightings`. It then subtracts `ens_mwh`, which is years-weighted.

## Suggested fix

Decision first (GK A / GK B): discounted energy to match the discounted cost, or both undiscounted. On undiscounted energy it is about 70 EUR/MWh. Not specific to the data centre: every staged hub uses this code (others not run here).
