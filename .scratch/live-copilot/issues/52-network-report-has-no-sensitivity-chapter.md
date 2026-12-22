<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 52 The network-study report has no sensitivity chapter

Status: needs-triage
Review: GK B
Blocked by: none
Size: M
Source: plan match 2026-12-22 (`.scratch/plan-match-2026-12-22/README.md`), checked on master f11b1555

## Problem

Issue 21, scope item 2 of the option the owner chose, asks for a base-and-cases table with the declared changes. The issue is done as the report stage and the chapter is not there.

## Evidence

- pypsa-gui/backend/services/reports/network_chapters.py:30-37 lists seven sections, none for sensitivities
- .scratch/live-copilot/issues/21-network-study-report.md:51

## User impact

A report cannot show the cases the user ran.

## Proposed fix

One chapter from the stored cases.

## Acceptance criteria

- [ ] A project with cases gets the chapter, each number passing the number audit; a project with none says so.
