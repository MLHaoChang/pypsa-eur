<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# GC-01q PowerFactory DGS: write closed bus-bus switches

Status: needs-triage
Review: GK A
Blocked by: none
Type: task
Parent: `.scratch/grid-compliance/spec.md`
Gated: **yes** (GK A2, gridspine)

## Why

`handoff/dgs_writer.write_dgs` reads no `net.switch` except to set a series capacitor's bypass
coupler (GC-01f slice 5). A closed bus-bus switch anywhere else is not written, so PowerFactory
sees its two buses apart where pandapower fuses them, and the load flows differ.

GK A2 ruling Q-5c on GC-01f slice 5: the drop is no longer silent. `DgsExport.notes` names each
such switch as not written. The note sits outside the `.dgs`, so a file without capacitors stays
byte-identical to the earlier writer's.

## What to build

- Write each closed (and open) bus-bus switch as an `ElmCoup` with two `StaCubic`, `on_off`
  from `closed`, using the attribute names `ingest/dgs_import` already reads.
- Decide whether a closed switch across a capacitor stays that capacitor's coupler only, or is
  written as well (two couplers on one pair).
- Drop the note for each switch that is now written. Pin the change to the `.dgs` with a test.
- Round trip: write → `dgs_import` → load flow equals pandapower's with the switch closed.
- Decide what happens to line and transformer switches (`et` `l` / `t`); today an open one is
  also not written.

## Verify on first PowerFactory import

- The series-capacitor names `dgs_writer` writes (GC-01f slice 5) were not confirmed from the
  public technical reference: `ElmScap`, `ucn`, `xcap`, `rcap`
  (`SCAP_PENDING_VERIFICATION`). A misnamed attribute may be ignored on import and leave the
  capacitor at PowerFactory's default reactance; check each capacitor's Xc against the value
  the export notes list.
