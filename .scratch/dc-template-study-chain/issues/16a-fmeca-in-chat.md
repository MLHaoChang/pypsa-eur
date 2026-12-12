<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 16a The FMECA worksheet in chat

Status: done (absorbed by DC chain 38 PR A: `get_fmeca`)
Review: GK B
Blocked by: none
Size: S
Source: issue 16. The FMECA worksheet shipped without a chat tool (not_via_chat entry `fmeca_worksheet`, disposition `unbuilt`).
Severity: minor

## What

Give chat a read-only tool over `GET /api/results/fmeca`. It should list the single points of failure, the top rows by criticality and the truncation disclosure, using the same payload the FMEA tab reads. The workbook (`GET /api/results/fmeca.xlsx`) stays a download link.

## Acceptance

- The chat tool reads the route through the harness; its route-parity limitation (held-by-spec, this file) and the `fmeca_worksheet` not-via-chat entry are removed.
- With no single critical bus, it gives the same plain refusal as the tab.
