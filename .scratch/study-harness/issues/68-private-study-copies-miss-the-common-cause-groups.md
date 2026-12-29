<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 68 — A study's private project copy does not hold the common-cause groups

Status: needs-triage
Type: task
Gated: GK A
Likely files: pypsa-gui/backend/services/adequacy/front_runner.py (`_snapshot_sidecars`)

`front_runner._snapshot_sidecars` copies `solve_capture.sidecars()` for the front, the Monte Carlo loop, the private studies and compare. The common-cause groups (`adequacy_common_cause.json`) are not in that list, on purpose: they are a RAM input, and a groups edit must not mark those studies out of date (GK A (55) Q2-4). A contingency rule with a `common_cause` entry reads them from the project folder, so in such a copy it should be refused with "no common cause group named ...". Found by reading (app gatekeeper, plan of issue 66); not reproduced.

Issue 66 gave the queued solve's capture its own list for this file (`solve_capture.captured_only`).
