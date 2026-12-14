<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 71 Planning adds None to its notes for a RAM record with no rows

Status: needs-triage
Review: GK A
Size: S
Source: GK A (54) nit from the review of #2690 (DC chain 17), relayed by the coordinator

## What

In `services/study_chain/bundle_chain.py`, `_ram_rows` returns `(rows, None)` for a RAM record whose status is done. When that record's `constraints_out` is empty, `_run_planning` takes its no-rows branch and runs `r.notes.append(ram_reason)`, which appends `None` to the planning notes and to the result file. Every other no-floor path appends a `NO_FLOOR_HELD` sentence.

## Acceptance

- A done RAM record with no `constraints_out` rows gives planning a `NO_FLOOR_HELD` sentence, either `RAM_FLOOR_NONE` ("No firm floor is held: the RAM record holds none.") or a new constant of the same form. `None` is never appended.
- A test drives planning with a done RAM record with empty `constraints_out` and pins the note.
