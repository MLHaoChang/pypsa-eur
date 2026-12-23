<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E4-36: a battery behind a Link inside the site charges without the Link's limit

Status: ready-for-agent
Rank: A (a site can read as passing although it fails)
Area: E4

## What happens

The reliability simulation charges a battery from anywhere on the site, however small the Link in front of it. Example: a load of 10 MW for 8 hours a night with a 10 MW battery behind a Link of 1 MW. The simulation passes, although only 16 of the 80 MWh can be charged.

## What it should do

Charge in each hour at most what the Link can carry after the load behind it is served, with the Link's losses. Discharge back through a Link follows the same rule. A Link that is out carries nothing.

## Until then

E4-29 reads "not checked" for such a site and names the Link and both powers.

## Order

After E4-35, which changes the same storage code.

## Checks

- The example above, worked out by hand: 16 of 80 MWh.
- Verdicts of all nine templates before and after.
