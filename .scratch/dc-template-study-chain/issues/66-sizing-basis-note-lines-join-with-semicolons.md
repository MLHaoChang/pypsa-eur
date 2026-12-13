<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 66 The sizing basis note runs its lines together with "; "

Status: needs-triage
Review: UX
Size: S
Source: follow-up from issue 25, PR #2691
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only.

## What

`services/adequacy/sizing_loop_runner.py` `_join_basis` builds a comparison's `basis_note` by joining the `BASIS_NOTE` sentence and each `basis_lines` entry with "; " (a space only after a line that ends in a full stop). With several project options the loop does not follow (committable units, solve strategy, solver options), the note becomes one long chained sentence, which the UX rules elsewhere avoid (UX 44 on the EH report: no "; " chain).

## Acceptance

- Each basis line reads as its own sentence or list item where the comparison shows the note, in the UX reviewer's wording.
- Tests that read `basis_note` are updated to the new shape; no line is dropped.
