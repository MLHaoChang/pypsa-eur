<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 25 A SiteLegend band row can wrap a swatch away from its label

Status: needs-triage
Review: UX
Size: S
Source: UX (48) follow-up from the review of #2681

## What

`components/SiteLegend.tsx:42` and `:48` lay each band row out as one `flex flex-wrap` span of loose swatches and labels. At narrow widths the last swatch can sit at the end of one line while its "≥ x %" starts the next.

## Acceptance

- Each swatch and its label wrap as one unit (e.g. a nowrap group per band) in every band row.
- A narrow-width shot shows no orphaned swatch.
