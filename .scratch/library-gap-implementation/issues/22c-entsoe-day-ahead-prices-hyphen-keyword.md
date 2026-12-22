<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# LG-22c: a hyphenated "ENTSO-E" price ask misses the Library guidance entry

Status: ready-for-agent
Type: implementation
Priority: P3
Group: Shared
Blocked by: none
Model tier: sonnet
Size: S
Gated: no
Review: GK B

## Gap

The `entsoe_day_ahead_prices` entry in `services/not_via_chat.d/claude-scu06-s1-entsoe-routes.json` has the keyword `entsoe`, and `find_capabilities` splits "ENTSO-E" into `entso` and `e`. "Fetch ENTSO-E prices for Germany" therefore never returns the Library guidance on master; only the unhyphenated "ENTSOE" does. Found in the LG-22 (#3031) review.

## Proposed scope

Add the keyword `entso` to that entry. Tests: "Fetch the ENTSO-E day-ahead prices for DE-LU 2024" returns "ENTSO-E day-ahead prices"; the LG-22 switch entry still does not answer a price ask.

## Acceptance

- Hyphenated and unhyphenated price asks both reach the Library entry.
- The ENTSO-E switch-entry tests from LG-22 pass unchanged.
