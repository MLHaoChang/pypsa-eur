<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 07 The achieved renewable fraction is on no results screen

Status: needs-triage
Review: GK B + UX
Blocked by: none
Size: S
Source: plan match 2026-12-22 (`.scratch/plan-match-2026-12-22/README.md`), checked on master f11b1555

## Problem

Issue 01 asked for it in the results. The route exists and only chat reads it.

## Evidence

- pypsa-gui/backend/routers/results.py:1003 `GET /results/renewable_fraction`; no frontend caller

## User impact

A user sets a minimum renewable fraction and cannot see what was achieved.

## Proposed fix

Show it on the results summary beside the target.

## Acceptance criteria

- [ ] After a solve, the achieved fraction shows with its definition, and the target when one is set.
