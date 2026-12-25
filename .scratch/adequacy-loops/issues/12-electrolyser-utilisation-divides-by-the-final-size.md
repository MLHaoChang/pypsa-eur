<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 12 — The electrolyser utilisation gate divides by the final size in every period

Status: ready-for-agent
Model tier: opus
Size: S
Blocked by: none
Gated: GK A
Likely files: pypsa-gui/backend/services/run_gates.py
Type: task

## What

`run_gates._electrolyser_utilisation` gives one utilisation per investment period. The function it calls divides each period's dispatch by `copt.solved_capacity`, an electrolyser's final size, also in the periods before its later steps are built.

The utilisation of the early periods therefore reads too low. Against the lower end of the rule's band that is a false fail; against the upper end it is a false pass. Example: 10 MW built in 2030 and 20 MW in 2040, run at full power in 2030, reads 33 % there and not 100 %.

The check that the dispatch stays within the capacity uses the final size too, so it misses a dispatch above the steps in service.

## Acceptance

- Each period divides by the capacity in service in it (`activity.ActivityContext.capacity_by_period`); the example reads 100 %.
- A network without Link steps gives the same value as before.
