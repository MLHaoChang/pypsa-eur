<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 24 Contracts that could not be settled vanish from Contracts & revenue

Status: needs-triage
Review: GK B + UX
Blocked by: none
Size: S
Source: plan match 2026-12-22 (`.scratch/plan-match-2026-12-22/README.md`), checked on master f11b1555

## Problem

A contract that fails to settle is dropped with a flag. The tab reads no flags. If no contract settles and no export is priced, it says "No contracts are set", which is false.

## Evidence

- pypsa-gui/backend/services/results/billing.py:216 and :363 write `contract_not_settled:<id>:<reason>`
- pypsa-gui/frontend/src/pages/results/ContractsRevenueTab.tsx:65-73 builds its empty state from the line count; no `flags` anywhere in the file

## User impact

A user believes a PPA or swap is missing or earns nothing.

## Proposed fix

List each unsettled contract with its reason; keep "No contracts are set" for a project with none.

## Acceptance criteria

- [ ] A project with one settled and one unsettled contract shows both, the second with its reason.
- [ ] A project whose contracts all fail never reads "No contracts are set".
