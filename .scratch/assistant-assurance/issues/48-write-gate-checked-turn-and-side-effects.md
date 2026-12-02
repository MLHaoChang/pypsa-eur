<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Write gate: the checked-turn path and the effects a rollback cannot undo

Status: needs-triage
Model: Opus
Review: GK B
Blocked by: AA 39 (b) (`harness/write_gate.py`)
Size: M
Type: task
Source: AA 39 (b), GK B (79) plan GO condition 10

## What is left

AA 39 (b) gates the four row-write tools (`outcomes.ROW_WRITE_TOOLS`) in ordinary turns. Three things stay outside it:

1. **The checked-turn path.** `update_component` in a checked turn runs through `harness.effects.execute` (`harness/loop.py`, `invoke_handler`), which has its own strict contract and no backup/restore. Decide whether that path needs the gate too, or whether its pre-effect contract already makes an extra edit impossible.
2. **The site footprint on disk.** `delete_component` / `batch_delete_components` call `purge_component_side_data` (`services/network_crud.py`), which removes the asset's footprint with `site_service.remove_asset_footprint_on_disk`. A rolled-back delete gets its row back but not that file. The options are to defer the disk removal until the gate commits, or to back the file up with the network.
3. **The change log.** `change_log_service.log` records the handler's change before the gate decides. A rolled-back call leaves that entry in place. The options are a compensating "undone" entry, or logging only after the commit.

## Comments
