<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 01 (B) An imported project's grid study never reads out of date

Status: ready-for-agent
Area: project bundle, investment case
Source: gatekeeper review of engine finding E7-05, 2026-12-22

A bundle carries the purchase tables but not `run/campus_compliance.csv` or `run/campus_manifest.json`. `_results` is then None, so `owner_assets_response` answers `stale: false` whatever the user changes. The investment case of an imported project counts the original design's equipment after the load has changed.

The bundle also leaves out `settings.json` (N-1, margin, grid code, tap control) and `run_milp/`, so a new run in the imported project starts from the defaults, and a project whose joint optimisation counted shows the least-cost purchases.

**Fix.** Carry what `services/campus_copy.py` carries for Save As, and bind the run to the imported network file the same way. Keep the uploaded grid-code documents out.

**Acceptance.** Import, change the load, solve, save: the investment case refuses the equipment. Import unchanged: the same first investment and equipment, for both methods. An older bundle still imports, and its equipment reads out of date or is named as not checked.
