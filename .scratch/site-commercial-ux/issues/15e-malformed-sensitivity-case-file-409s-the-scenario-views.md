<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 15e A malformed sensitivity_case.json 409s the whole scenario view

Status: done
Found by: GK B (107) on #2961 (SCU 15d).

## Problem

`services/results_workbook/scenarios.py::_cases` reads each child's `sensitivity_case.json` with `workflow_tools._read_json`, which refuses a file that is not a JSON object with `unreadable_study_artifact` (409). One such child fails `GET /results/party-scenarios` and the results workbook's Scenarios sheet as a whole, taking every other scenario with it. 15d's `gather_branched` guards its own read (that branch goes to `omitted`), but the older gather runs first on the route, so the route still 409s. Pre-existing; not caused by 15d.

## Fix direction

Guard the per-child read in `_cases` like `gather_branched` does: count the child as unreadable, keep the others. Pin with a route test on a real `[1]` file.

## Delivery record

`_cases` now guards the per-child read (warning logged, child counted in `Scenarios.unreadable`, others kept). The count joins `not_shown`: the workbook About row reads "case file unreadable N" and the Scenarios sheet note says "its case file cannot be read"; the route already names the child in `omitted` via `gather_branched`. Tests: `test_a_sensitivity_child_holding_a_non_object_case_file_never_409s_the_route`, `test_a_non_object_case_file_is_counted_unreadable_and_the_others_stay`.
