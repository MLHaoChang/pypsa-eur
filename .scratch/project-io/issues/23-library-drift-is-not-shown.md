<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 23 Library items that changed or went missing are not shown when a project opens

Status: needs-triage
Review: GK B + UX
Blocked by: none
Size: S
Source: plan match 2026-12-22 (`.scratch/plan-match-2026-12-22/README.md`), checked on master f11b1555

## Problem

Opening a project reports items that are newer in the library or whose pin is lost. The frontend never reads the field.

## Evidence

- pypsa-gui/backend/routers/projects.py:4188 returns `library_issues`; no frontend file mentions it

## User impact

A user works on old or missing library data without being told, except for tariffs and contracts, which have their own chip.

## Proposed fix

Show the list once on open, with a link to each item.

## Acceptance criteria

- [ ] Opening a project with a newer or lost item names it; one with none shows nothing.
