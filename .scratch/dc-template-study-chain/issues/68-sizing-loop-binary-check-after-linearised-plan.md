<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 68 No binary operational check after a linearised sizing plan

Status: needs-triage
Review: GK A
Size: M
Source: follow-up from issue 25, PR #2691 (Skipped)
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only.

## What

`run_simulation` runs the mandatory binary operational check (`services.solver.process_uc.binary_check`, via `services/solver_service.py`) after a plan solved with linearised unit commitment. The sizing loop now commits units with the same linearisation (`plan_uc`) but does not run that check, so a sized result planned on linearised commitment is never confirmed against binary operation.

## Acceptance

- After a final solve whose `info["uc"]` is linearised, the loop runs the binary operational check, or its verdict says it did not.
- A failed check is named on the verdict row; a test covers pass and fail.
