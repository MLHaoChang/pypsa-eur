<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 03 The equipment schedule gives the smallest unit as the rating of a group of unequal transformers

Status: ready-for-agent
Size: S
Review: UX
Source: UX review of the missing-solution fix, 22 December 2026

## What

`pypsa-gui/backend/services/equipment_schedule.py` takes the declared rating of a transformer group from `unit_rating_mva`, which is the smallest unit's. A group of 63 and 5 MVA therefore reads 5 MVA.

## Wanted

The schedule names the units one by one, "63 + 5 MVA", from `unit_ratings_mva` in the sizing table, as the Transformers table does. Equal units stay as they are.
