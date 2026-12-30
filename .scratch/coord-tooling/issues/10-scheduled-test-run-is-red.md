<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 10 The scheduled full test run has failed twice in a row

Status: needs-triage; not confirmed (checked 2026-12-30): Whether the scheduled full test run has since passed cannot be checked from here.
Review: GK B
Blocked by: none
Size: S-M
Source: plan match 2026-12-22 (`.scratch/plan-match-2026-12-22/README.md`), checked on master f11b1555

## Problem

Runs 50613674998 (2026-12-20) and 50801324269 (2026-12-21, ec743a0b7) failed; the five before were cancelled. Merge CI skips the browser journeys, so a green PR does not show it.

## Evidence

- 2026-12-21, browser journeys: `eh_datacenter (full)` 35/36, "Grid study: run it, the Grid code table shows PCC compliance", 60 s timeout
- `test_torsional_bands.py::test_without_bands_or_with_shaping_off_the_controller_is_masters` (both cases): the output hash differs from the pinned one; cause not settled (a real change, or a numeric difference between machines)
- `test_projects_tenancy.py::test_dismiss_is_not_refused_by_active_project_foreign_lock` and `test_profile_gen_pending_io.py::test_pending_writes_beside_each_other_and_a_network_save_load_all_land`: not diagnosed

## User impact

A regression in the data-centre journey could reach users unseen.

## Proposed fix

Diagnose each; keep every test as strict as it is.

## Acceptance criteria

- [ ] One scheduled run completes green.
