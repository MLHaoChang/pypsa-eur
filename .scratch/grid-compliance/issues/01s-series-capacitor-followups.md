<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# GC-01s Series capacitors: follow-ups from GC-01f slices 6 and 7

Status: needs-triage
Review: GK A
Blocked by: none
Type: task
Parent: `.scratch/grid-compliance/spec.md`
Gated: **yes** (GK A2, gridspine)

## Why

GK A2 OK'd GC-01f slice 6 (#2295) and slice 7 (#2296) and asked for these small follow-ups in one
issue.

## What to build

1. **State of a capacitor that is out of service and bypassed** (`gridspine/static/campus_flow.py`,
   `series_cap_flow`). The check for a closed bus-bus switch across the capacitor comes before the
   `in_service` check, so a capacitor that is both out of service and switched across reads
   `bypassed`, not `out_of_service`. `series_caps.bypass` produces exactly that pair (an N-1 bypass),
   so first decide which state each combination should report and state the rule in the
   docstring:
   - in service with a closed switch across;
   - out of service with a closed switch across (`SC.bypass`);
   - out of service with no closed switch across.

   Then pin each combination with a test, keeping `i_ka` NaN, never 0 A, wherever the state is
   out of service.
2. **Citations hold no internal reference** (`tests/gridspine/test_emt_series_caps.py`,
   `test_every_cap_field_has_a_unit_and_every_emt_one_a_public_citation`). It checks that each
   EMT-only series-capacitor field cites IEC 60143 or TRGC. Also assert that no citation carries
   an internal reference: an issue or plan id (`GC-`, `GK`, `plan C`), a file path or a client
   name.
3. **Slice 6 nits** (#2295, PyPSA nodal export):
   - The PR body's netCDF wording now reads "identical netCDF content" (the bytes differ even
     between two master runs); carry the same wording into any doc or note that repeats it.
   - `tests/gridspine/test_pypsa_series_caps.py::test_the_planning_slice_refuses_a_load_or_unit_on_a_merged_away_bus_by_name`:
     also assert that the output directory then holds only `error_dispatch.json`.
   - `producers/pypsa_nodal.to_pypsa`: when a bypass merges the two ends of a line parallel to the
     capacitor, the line becomes a self-loop (bus0 == bus1). Name it in
     `n.meta["gridspine_notes"]`.

## Acceptance

- Each case of item 1 has a test, and the docstring states the rule.
- The E6 test fails on a citation that holds an internal reference.
- The merged-away test checks the directory contents; the self-loop note has a test.
