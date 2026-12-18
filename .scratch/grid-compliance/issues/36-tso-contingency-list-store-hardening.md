<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# TSO contingency list: close the crash window and keep importer text off the row

Status: done
Model: claude-opus-5-5
Review: GK A2 + GK B
Blocked by: GC-26 (#2354)
Size: S
Type: task
Source: GK A2 (11) OK on #2354 (GC-26)
Built in: #2375 (merged a6410ad4)

## What is left

1. **Crash window between the list rename and the record rename.** `put_contingency_list` writes the list file(s) and
   then `meta.json`. If the process dies between the two renames while the format stays the same, the new bytes sit
   beside the old record. The lock-free fingerprint read (`_contingency_now`, which reads only `meta.json`) then says
   the run still answers, so the row shows the old result as current. The run's own byte check refuses the store.
   Fix: content-addressed file names (the record names `tso-<sha>.con`), or have the polled read check that the
   files the record names exist with the recorded sizes.
2. **Importer text on the row.** A `ContractError` raised while the run reads its copy reaches the row as
   `The planning screen could not run: <importer text>`, and that text can quote lines of the list. Map it to the
   upload path's fixed sentences (`_read_refusal`: line number and next step only).

## Done when

- A test kills the write between the two renames. The planning row then reads unknown or out of date, never the
  earlier result as current.
- A run-time importer refusal shows a fixed sentence with its line number on the row, and no list text.
