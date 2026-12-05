<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 16 Bill and Contracts & revenue cannot show a demo-tariff label (#1174)

Status: needs-triage
Review: UX
Source: UX review of PR #2394 (guided-results 08).

## Problem

The UX plan asks for a visible demo-data label wherever the totals use demo tariffs. No billing, provenance or solver-config field says a tariff is demo data, so the Bill and Contracts & revenue tabs cannot show one. Only reserve products carry `price_source: "demo"`.

## Needs

A backend flag on the tariff or the billing provenance, then the label on both tabs. Backend change: ask the owner first.
