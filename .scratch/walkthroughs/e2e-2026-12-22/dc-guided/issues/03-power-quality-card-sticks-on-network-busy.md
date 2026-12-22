<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Power-quality card sticks on "could not be read" after a passing network_busy

Status: ready-for-agent
Severity: minor
Area: E2E 1, data centre, Guided (2026-12-22)

## What happened

Create a project from the template and open Loads & demand: the first GET answers 409 `network_busy` ("The network is being changed; try again."). The card says "Not available for this run. The power-quality check could not be read. Try again in a moment." and has no retry; it stays so until remounted. Seen four times in the walk.

## Cause

`usePowerQuality` has `retry: false`.

## Suggested fix

Retry on `network_busy` only, a few times with a short delay. The permanent refusals (`pq_settings_unreadable`, `study_basis_unreadable`, `cooling_plant_unreadable`, `pq_check_refused`) read with the same "try again" sentence in the card (their message appears only in a toast): show the message in the card. The permanent-refusal half comes from the code review and a vitest, not from the walk.
