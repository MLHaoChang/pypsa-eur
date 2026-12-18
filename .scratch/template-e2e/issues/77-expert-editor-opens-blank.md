<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 77 — The Expert asset editor sometimes opens with blank fields

Status: needs-triage
Review: GK B
Blocked by: none
Size: S
Source: te 31 (CI journeys, #2553)
Severity: wrong behaviour (a save is blocked until the fields load)
Area: GK B (app: `pypsa-gui/frontend/src/layout/properties/cardKit.tsx` `EditShell`, `saveDisabled`)

## What

Opening an asset editor from the command palette (Ctrl+K, "capacity", Enter) on `eh_datacenter` sometimes shows the editor with empty fields (`p_nom` blank) or fields filled while Save is still disabled ("The fields are loading"). CI and local runs hit it. Closing and reopening the editor fills it.

The template-e2e journey works around it: `template-journeys.mjs` waits for the field to hold a value and for Save to be enabled, and reopens the editor up to three times.

## Expected

The editor opens with its fields loaded, or shows a loading state until they are, without a reopen. Then the retry loop in the journey is deleted.

## Done when

- The journey's Expert panel step passes with the retry loop removed, ten runs in a row.
