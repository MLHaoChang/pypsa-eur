<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# The front reads stale after a campus draft that keeps the frequency

Status: needs-triage
Review: GK A
Blocked by: none
Size: S
Type: bug
Source: te 59 item 1 (#2653), GK A (52) condition A4

## What is wrong

`front_runner.front_edited_since` compares the front's `sidecar_digests` against
the bytes of every solve sidecar, including `campus_electrical/campus_input.yaml`.
A solve reads that file only for its `campus.f_hz` (`solver.island.campus_f_hz`),
so a campus draft or edit that keeps the frequency reads the front stale even
though none of its inputs changed.

#2653 fixed the same loop for the EH study (study → campus draft → every grid
check read "live"). The EH study's basis now records the campus file by its
effective frequency (`front_runner.study_basis` / `study_basis_changed`).
GK A asked to leave the front's basis unchanged in that PR.

## What done looks like

- The front's basis records the campus file by its effective frequency, with an
  unreadable campus file reading unknown, as the EH study's does; reuse
  `study_basis`.
- Test: a front, then a campus draft that keeps f_hz, still reads current; a
  frequency change reads stale.

## Comments
