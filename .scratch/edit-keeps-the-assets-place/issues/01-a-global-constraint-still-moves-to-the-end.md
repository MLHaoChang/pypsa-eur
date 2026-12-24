<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 01 (C) Editing a global constraint still moves it to the end, and the results lose their "current" mark

Status: ready-for-agent
Area: network edit routes
Source: review of engine finding E7-03, 2026-12-22

`services/network_global_constraints.py` updates a constraint by its own remove and add. Sending constraint `a` of `[a, b]` again without a change gives `[b, a]`, and the results section goes from "fresh" to "not_run".

**Fix.** Keep the order as `services/network_crud.py` does for assets (`_table_order`, `_keep_table_order`).

**Also check.** `services/dc_candidates.py` (`apply`, `restore`) removes generators and adds them again at the end; its effect on "out of date" is not tested.
