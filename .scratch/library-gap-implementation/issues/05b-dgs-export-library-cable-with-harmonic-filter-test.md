<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# LG-05b Test a DGS export with both a library cable and a harmonic filter

Status: needs-triage
Review: GK A
Blocked by: 05
Size: S
Source: GK A N4 on #2911 (LG-05 PR2), non-blocking; relayed by the PR2 builder at hand-off

## What

LG-05 PR2 (#2911) gave library cables an `r_basis` and made the DGS writer emit the 20 °C resistance for them. No test covers a DGS export of a campus that holds both a library cable (with `r_basis`) and a harmonic filter, so the interaction of the two in `gridspine/handoff/dgs_writer.py` is unpinned.

## Acceptance

- A DGS export of a campus with a library cable and a harmonic filter writes the cable's R at 20 °C (as `cable_r.line_r20`) and the filter's rows unchanged from an export without the cable (test)
