<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 79 A measured load trace can be stored but nothing in the app stores or reads one

Status: needs-triage
Review: GK A + UX
Blocked by: none
Size: M
Source: plan match 2026-12-22 (`.scratch/plan-match-2026-12-22/README.md`), checked on master f11b1555

## Problem

Issue 52 built the store and the shape reader for a measured trace. No route, chat tool or screen calls them, and the smoothing run does not pass the trace on.

## Evidence

- pypsa-gui/backend/services/dc_hires_measured.py:140 `store_measured` and :177 `load_measured` have no caller outside tests
- pypsa-gui/backend/services/solver/load_smoothing_run.py:78 calls `generate_windows(spec, load, timezone=timezone)` with no measured trace

## User impact

A user with a measured trace cannot use it; results stay on the synthetic one.

## Proposed fix

An upload on the high-resolution load card, and the stored trace passed into the run.

## Acceptance criteria

- [ ] A user uploads a trace and the run's record names it as the source.
- [ ] Without a trace, results are byte-identical.
