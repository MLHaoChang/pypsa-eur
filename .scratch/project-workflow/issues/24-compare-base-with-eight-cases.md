<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 24 Sensitivity compare shows two scenarios, not the base and up to eight cases

Status: needs-triage; partly done (#812), checked 2026-12-30; left: The server can compare a base with its cases in one read, but the screen still compares only two.
Review: GK B + UX
Blocked by: S5
Size: M-L
Source: plan match 2026-12-22 (`.scratch/plan-match-2026-12-22/README.md`), checked on master f11b1555

## Problem

The sensitivity design asks for one table and overlaid charts over the base and up to eight cases. S5 covers the banner and the cap only.

## Evidence

- .scratch/project-workflow/integration-sensitivities.md:151-172
- pypsa-gui/frontend/src/pages/CompareView.tsx:95-96 holds sides `a` and `b` only

## User impact

A user compares cases two at a time.

## Proposed fix

An N-way table and overlay, with a list of cases that cannot be compared and why.

## Acceptance criteria

- [ ] Base and eight cases show in one table and one chart.
- [ ] A case that cannot be compared is listed with its reason.
