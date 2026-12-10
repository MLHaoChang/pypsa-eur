<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# The CFE basis line lacks its closing full stop

Status: ready-for-agent
Model: claude-sonnet-5-5
Review: UX
Size: XS
Source: GR 17 nit
Confidentiality: SAGC-1. Generic engineering only.

## What

The carbon-free-energy basis line in the report ends without a full stop; add it.

## Where

`grep -rn "basis" pypsa-gui/backend/services` in the report builder; a golden document may pin the text.

## Why it matters

Consistency with the other caveat lines.
