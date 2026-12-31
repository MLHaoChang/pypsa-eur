<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# GC-01n DC sensitivities: a line open at one end by a line switch

Status: needs-triage; partly done (#2291), checked 2026-12-30; left: Outage results for a line already open at one end come out right, but its column in the factor table still holds non-zero factors and the issue's first test is missing.
Review: GK A
Blocked by: none
Type: bug
Parent: `.scratch/grid-compliance/spec.md`
Gated: **yes** (GK A2, gridspine)

## Why

`lodf.dc_base` keys each branch by its bus names (`branch_keys`) and builds the transfer
`D[l, k]` from those buses' PTDF columns. A line held open at one end by an open `et='l'`
switch stays in pandapower's ppc, but there it ends at an auxiliary bus, not at the named
bus. Its own outage row and column therefore use the wrong terminal, and an outage of a line
that is already open does not read as "changes nothing". This predates GC-01f; GK A2 found it
on #2291 (2c, N2b).

## What to build

- Key a line with an open line switch by the bus the ppc actually connects, or refuse it
  by name in `dc_base`, the same way a dead branch is refused today.
- Test: a line open at X by a switch. Its N-1 equals rundcpp of the net with that line out
  of service (no change), and the outage of its parallel line reads islanding.
