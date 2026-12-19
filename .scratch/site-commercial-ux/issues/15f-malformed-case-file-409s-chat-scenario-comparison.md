<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 15f A malformed sensitivity_case.json 409s the chat's scenario comparison

Status: done (PR claude/scu15f-malformed-case-chat)
Found by: GK B (108) on #2973 (SCU 15e), which left it out of scope.

## Problem

`harness/sensitivity_comparison.py::compare_scenarios`, in the list-all branch (`case_project_ids is None`, around line 176), reads each child's `sensitivity_case.json` with an unguarded `wt._read_json`. That refuses a file that is not a JSON object with `unreadable_study_artifact` (409), so one malformed child fails the chat's comparison for every case. Same defect as 15e, in the chat path.

## Fix direction

The 15e pattern: guard the per-child read, count the child as unreadable, keep the others. Pin with a test on a real `[1]` file.
