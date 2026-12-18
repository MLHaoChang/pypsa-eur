<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 17 Run freshness follow-ups from project-io 07

Status: needs-triage
Model: claude-sonnet-5-5
Review: GK B + UX
Blocked by: none (07 done, #2585)
Size: S
Source: project-io 07 builder's hand-off (#2585)

## What is left

- A stale badge for a gridspine run in `GridspinePanel` and `AppHeader` (UI), reading the new freshness fields.
- `workflow_tools._study_state` still checks file mtimes; switch it to `freshness` (GK B).
- The `gridspine_get_stage_status` tool description does not name the new fields (harness).
