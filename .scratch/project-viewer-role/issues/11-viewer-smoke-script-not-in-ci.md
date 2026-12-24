<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 11 The viewer-role smoke script does not run in CI

Status: needs-triage
Review: GK B
Blocked by: none
Size: S
Source: plan match 2026-12-22 (`.scratch/plan-match-2026-12-22/README.md`), checked on master f11b1555

## Problem

Issue 05 asked for it in CI. The script exists and no workflow calls it.

## Evidence

- pypsa-gui/frontend/scripts/smoke-viewer-role.mjs; no match under .github/

## User impact

A change could let a viewer edit without a test failing.

## Proposed fix

Add it to the browser journey job.

## Acceptance criteria

- [ ] The job runs the script and fails when it fails.
