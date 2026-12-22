<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 22 User-added result charts (DASHBOARD-1) were never packaged

Status: needs-triage
Review: GK B + UX
Blocked by: none
Size: L
Source: plan match 2026-12-22 (`.scratch/plan-match-2026-12-22/README.md`), checked on master f11b1555

## Problem

The owner chose a dashboard where users add charts by asking the assistant or in a chart builder, see them for the base and every sensitivity case, and choose which go into the report. Only the default headline strip and report chart pinning exist.

## Evidence

- `docs/agents/owner-decisions.md` DASHBOARD-1
- pypsa-gui/frontend/src/pages/results/HeadlineStrip.tsx
- .scratch/assistant-memory/plan.md:315-326 waits for this package

## User impact

Users cannot add or keep their own charts.

## Proposed fix

Spec first, reusing `services/chart_spec.py`; then saved charts on Results, the builder, and the report choice.

## Acceptance criteria

- [ ] An added chart is saved, drawn for the base and each case on shared axes, and can be put in the report.
