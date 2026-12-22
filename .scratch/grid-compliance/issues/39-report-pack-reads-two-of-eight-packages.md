<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 39 The TRGC report pack and tracker read two of eight packages

Status: needs-triage
Review: GK A + UX
Blocked by: none
Size: M-L
Source: plan match 2026-12-22 (`.scratch/plan-match-2026-12-22/README.md`), checked on master f11b1555

## Problem

Results from GC-01 to GC-06 read "pending" in the tracker and the pack, though those packages are built. The sections for documents 09, 10 and 11 also name them as their source.

## Evidence

- pypsa-gui/backend/services/grid_compliance/sources.py:37 `SOURCES` holds GC-07 and GC-08
- pypsa-gui/backend/services/grid_compliance/pack.py:90-106 `DOCUMENT_SECTIONS`

## User impact

Users are told results are not in when they exist.

## Proposed fix

One source per package, one PR each, starting with the ones whose results are stored per run.

## Acceptance criteria

- [ ] A project with a finished GC-02 run shows it as present in the tracker and the pack.
- [ ] A package that has not run still reads pending.
