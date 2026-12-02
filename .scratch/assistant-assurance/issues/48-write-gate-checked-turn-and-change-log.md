<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Write gate: the checked-turn path and the change log

Status: needs-triage
Model: Opus
Review: GK B
Blocked by: AA 39 (b) (`harness/write_gate.py`)
Size: M
Type: task
Source: AA 39 (b), GK B (79) plan GO condition 10

## What is left

AA 39 (b) gates the four row-write tools (`outcomes.ROW_WRITE_TOOLS`) in ordinary turns. It defers a delete's site footprint purge to the commit, so the footprint is not lost on a rollback. Two things stay outside the gate:

1. **The checked-turn path.** `update_component` in a checked turn runs through `harness.effects.execute` (`harness/loop.py`, `invoke_handler`), which has its own strict contract and no backup/restore. Decide whether that path needs the gate too, or whether its pre-effect contract already makes an extra edit impossible.
2. **The change log.** `change_log_service.log` records the handler's change before the gate decides. A rolled-back call leaves that entry in place, and it reads as applied ("Deleted load 'L1'"). The options are a compensating "undone" entry, or logging only after the commit.

## Comments
