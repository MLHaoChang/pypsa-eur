<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 56 Time-base fidelity: annual cost and storage-throughput error

Status: needs-triage
Model tier: opus
Review: GK A
Blocked by: 12
Size: M
Source: GK A plan verdict on issue 12 (answer 2)
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only.

## What

The time-base fidelity route (issue 12, `GET /api/projects/{name}/time-base-fidelity`) judges the 12 linked days on net-load figures only: severity, peak net load and renewable yield. The spec's tolerances for annual cost (±3 %) and storage throughput (±10 %) need an LP solve on the 8760 h year and one on the 288 h time base (`tests/test_linked_days_fidelity.py`). Add them as an explicit, user-started run: store the two solves' figures, show them beside the net-load metrics, and fold them into the score only once they exist. Until then the view says they are not evaluated.
