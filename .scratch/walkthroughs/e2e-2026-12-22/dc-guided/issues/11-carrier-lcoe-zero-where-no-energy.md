<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Results workbook: "LCOE by carrier" is 0 where the carrier served no energy

Status: needs-triage
Severity: minor
Area: E2E 1, data centre, Guided (2026-12-22)

## What happened

Seen in the walk: battery 0 EUR/MWh in 2027 and 2030, when none is built. The code review also got gas 0 in periods with no gas energy. The sheet's own note says such a cell has no LCOE.

## Cause

`_lcoe` in `services/compare/economics.py` returns 0.0 for zero dispatch.

## Suggested fix

Return None; check the Compare readers.
