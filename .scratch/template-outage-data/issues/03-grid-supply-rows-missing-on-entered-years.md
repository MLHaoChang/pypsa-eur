<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 03 A data centre created for other years loses the grid supply's source rows

Status: ready-for-agent
Type: template data

Seen in a run on master 05ac647b: `template_meta()` for entered years (2031 to 2046 single, 2028 to 2046 staged) returns no `grid_supply_outage_rate`, no `grid_supply_mttr` and no "load-side BESS" row. The shipped years have all three. The network carries the same grid supply values in both cases, so the project then shows no source for them.

Cause: the rows are added to `TEMPLATE_META` when the module loads. For entered years `template_meta()` starts from `_PLANNED_META`, which was built without them.

Fix: add them in `template_meta()`, as `outage_ledger()` does for the transformer, the feeder and the grid connection, and test both paths.
