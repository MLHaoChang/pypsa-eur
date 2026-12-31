<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E1-13b — Power wasted through a store behind two Links is not flagged

Status: needs-triage
Rank: B
Blocked by: #3247
Type: bug

## What

When a plant earns more than it costs to run, the solve gains by making power that nobody needs and losing it in a battery that charges and discharges in the same hour. Paying for removed CO₂ (#3247) can do this. So can any other negative running cost.

Measured by GK A2 in the review of #3247: a load of 8 MW and a plant that removes 0.75 t/MWh, costs 50 EUR/MWh and is paid 100 EUR/t. With a battery of 10 MW the plant makes up to 13.7 MW, and the total falls from −5,600 to −6,930 EUR.

The plausibility check flags this for a StorageUnit. A Store behind a charging and a discharging Link does the same and is not flagged.

## Acceptance

- A Store whose charging and discharging Links both run in the same hour is flagged as a StorageUnit is, with the same limits.
- A split storage that does not charge and discharge at once is not flagged.
- No solve result changes.
