<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 81 Linked representative days and firm-power settings have no control, though the issues that promised them are done

Status: needs-triage
Review: GK A + UX
Blocked by: none
Size: M
Source: plan match 2026-12-22 (`.scratch/plan-match-2026-12-22/README.md`), checked on master f11b1555

## Problem

Seven solver settings are marked "not offered yet", naming a control that lands with DC chain 12 or the DC chain 20 results follow-up. Both are done without it.

## Evidence

- pypsa-gui/backend/services/asset_schema/settings.py `NOT_OFFERED_SETTINGS`: `lf_time_base`, `lf_linkage`, `lf_day_selection`, `firm_power_k`, `firm_power_availability_target`, `firm_power_bess_duration_h`, `firm_power_unit_mw`

## User impact

The engine work cannot be switched on, so the time-base fidelity view never fills for a user.

## Proposed fix

Expert controls for both groups; remove the seven entries.

## Acceptance criteria

- [ ] Each setting can be set in Expert and reaches the solver.
- [ ] The seven `NOT_OFFERED_SETTINGS` entries are gone.
- [ ] Unset values solve as today.
