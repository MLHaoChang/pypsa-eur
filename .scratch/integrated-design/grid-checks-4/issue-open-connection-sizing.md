<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Transformer sizing on a site whose grid connection is normally open

Status: ready-for-agent

Blocked by: #3112 (it adds the column `not_judged` to the sizing table)

`campus_flow.held_groups` leaves out only the transformers at the connection point. `size_transformers` sizes every other one, single or in a group, from `solve_cases`, a load flow with the connection closed. The site does not run that way. No template shows it: neither microgrid has such a transformer.

Decided by GK GridSpine (12) in its review of #3115: mark these groups "not judged"; do not wait for the island load flow.

1. Every group that `held_groups` does not leave out is concerned, also a single transformer.
2. `adequate` is not True, there is no recommended size, and the reason is in the row. `transformer_loading` then cannot pass, and purchases and the joint optimisation neither buy nor shrink such a transformer.
3. Build on the column `not_judged` of #3112. `campus_compliance` refuses that column without `supply` today: change the check so that it asks for switches and not for the column.
4. Tests: a site with an open connection and one inner transformer, and one with two in parallel. The same site with the connection closed stays byte-identical, and so do all nine templates.

## Comments
