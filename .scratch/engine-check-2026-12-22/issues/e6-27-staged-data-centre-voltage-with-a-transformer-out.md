<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E6-27 The staged data centre template falls just below the voltage limit with one transformer out

Status: needs-info
Rank: B (a true "fails" on a shipped template, once GK GridSpine confirms it)
Review: GK GridSpine + second pass
Blocked by: #3291
Builder: fresh session
Source: measured in #3291, 24 December 2026

## Problem

#3291 judges every hour. Before, 26 of 504 hours were judged. In one of the others the staged data centre template reaches 0.94897 pu with one transformer out, against a limit of 0.95 pu. The template passed only because that hour was not looked at.

## To do

1. GK GridSpine confirms the verdict (hour, bus, tap position, reactive power in use).
2. Find what cures it with parts the site already has: tap position and step, reactive power of the UPS, battery and gensets within their ranges, then a capacitor. State the voltage each gives and its cost.
3. Prefer the control strategy over new equipment. Neither the check nor the limit is softened.
4. Check the other templates in every hour, with the same table.

## Acceptance

- [ ] The staged data centre holds the limit in every hour with one transformer out, or reads "fails" with the hour and the bus.
- [ ] A table with all nine templates before and after.
