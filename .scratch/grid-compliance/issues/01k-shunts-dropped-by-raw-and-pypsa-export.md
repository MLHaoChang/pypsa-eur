<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# GC-01k Campus shunts are dropped by the RAW writer and the PyPSA nodal export

Status: needs-triage; partly done (#3285), checked 2026-12-30; left: The PSS/E file now holds capacitor banks and reactors, but the PyPSA export still drops them without saying so.
Review: GK A
Blocked by: none
Type: bug
Parent: `.scratch/grid-compliance/spec.md`
Gated: **yes** (GK A, gridspine)

## Why

Found during GC-01j's sweep of everything that reads `net.shunt`:

- `handoff/raw_writer.py` lists the FIXED SHUNT section but writes no record, so a campus capacitor bank
  or shunt reactor is absent from the PSS/E case without a note;
- `producers/pypsa_nodal.py` reads no shunt at all.

The DGS writer writes `ElmShnt` with its current step; the harmonic and sub-synchronous scans
enumerate shunt states on purpose.

## What to build

- RAW: a fixed or switched shunt record per campus shunt at its present step (or a named refusal),
  tested against the RAW reader.
- PyPSA: the shunt as a `ShuntImpedance` at its present step (or listed as not exported).
