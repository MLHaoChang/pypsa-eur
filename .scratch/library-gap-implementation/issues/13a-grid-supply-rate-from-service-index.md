<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# LG-13a: Data-centre templates derive grid-supply FOR/MTTR from a service index

Status: ready-for-agent (owner decision LG13A-GRIDRATE: keep the values, label them "screening proxy from a service index, not a forced rate"; no value, digest or template version change)
Type: research-and-implementation
Priority: P3
Group: R5
Blocked by: 13
Gated: yes
Review: GK A
Source: GK A (61) plan verdict on LG-13, condition L6 (2026-12-18).

## Problem

`pypsa-gui/backend/project_templates/eh_templates.py` (`GRID_SUPPLY_FOR`, `GRID_SUPPLY_MTTR_H`, `grid_supply_outage_ledger`) sets the `grid_supply` generator's `outage_rate_value` = SAIDI / (60 x 8760) and `mttr_hours` = SAIDI / (60 x SAIFI) from the CEER-ECRB 7th Benchmarking Report, Table 2-18 (Slovenian TSO, 2011-2018 median year). It is labelled `assumed` and shows the formula (owner decision DC01-OUTAGE-1).

LG-13 step 3 says no rate is derived merely from SAIDI/SAIFI: a customer-weighted service index is not one asset's forced-hours ratio, and CAIDI is not a repair-time distribution. See `../research/lg13-reliability-sources.md`, map A.

## Constraints

- The `eh_datacenter` and `eh_datacenter_staged` templates are pinned (C3). Any change is a new template version; saved projects keep their values and digests (G13-5).
- DC01-OUTAGE-1 is an owner decision: changing the approach needs an owner question through the coordinator (2-4 options), not a builder's call.

## Options to put to the owner

1. Keep the derivation, add a named caveat that the figures are a screening proxy and not a forced rate (no value change).
2. Replace with a user-entered grid-supply rate and refuse the MC until one is entered.
3. Model the grid supply from an outage record with forced-event semantics once one is cleared (none today).

## Acceptance (draft)

- A saved project pinned to the current template keeps its values and digest.
- Whatever the owner picks, the ledger row states whether the value is a forced rate or a screening proxy.
