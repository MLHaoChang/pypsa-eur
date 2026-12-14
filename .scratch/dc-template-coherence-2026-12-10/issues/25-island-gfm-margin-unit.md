<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 25 "Grid-forming margin 0.000001" shows no unit

Status: needs-triage
Review: UX
Size: S
Source: UX (49) follow-up from the review of #2704 (DC COH 10)

## What

The island card's "Also set" list shows "Grid-forming margin 0.000001" with no unit, so the reader cannot tell a fraction, MW or per-unit. The value itself looks like a placeholder default.

## Acceptance

- The label or value states the unit (e.g. % of load or MW), and the default is checked for sense.
- Test of the shown text.
