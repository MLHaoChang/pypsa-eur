<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 15a Label the bare "Energy import" line in the party view

Status: ready-for-agent
Parent: issue 15 (K5). Raised by UX (50) on #2765.
Model: sonnet. Review: UX (50).

## Problem

On the DC template with a landlord 70 / tenant 30 bill split, the tenant's "My view" shows two lines: "Energy bill: energy import" and a bare "Energy import" (about -€135 k, counterfactual 0). The bare line is a cashflow line for the tenant with no tariff item, labelled from its value stream.

## Acceptance criteria

- [ ] Find where the line comes from (which report line, which counterparty rule).
- [ ] Its label says what it is, for example "Energy import, outside the bill".
- [ ] Hand-oracle test that pins the label.
