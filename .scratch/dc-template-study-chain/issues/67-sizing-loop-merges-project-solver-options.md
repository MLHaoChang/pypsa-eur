<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 67 The sizing loop does not merge the project's solver and presolve options

Status: needs-triage
Review: GK A
Size: M
Source: follow-up from issue 25, PR #2691 (Skipped)
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only.

## What

The loop's inner and final solves use the loop's own `solver_options`. The project's `solver_options` and `presolve_enabled` are not merged, so a sizing result can rest on different solver settings than the project solve; `basis_lines` names this ("the project's solver and presolve options are not merged"). Issue 25 shared the UC keyword construction with `run_simulation` but left the solver and presolve options out.

## Acceptance

- The loop's solves take the project's solver and presolve options through the same construction `run_simulation` uses, with the loop's own overrides stated.
- The basis line goes away once they are merged; a test pins identical solver kwargs between the project solve and a loop round.
