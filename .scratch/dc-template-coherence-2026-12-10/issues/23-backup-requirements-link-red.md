<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 23 The "Edit the backup requirements ›" link renders red

Status: needs-triage
Review: UX
Size: S
Source: UX (48) follow-up from the review of #2689 (DC COH 16); review-ux.md rule (ae)

## What

`pages/hubDesign/cards/BackupInputs.tsx:137` uses the accent-red text-link token for "Edit the backup requirements ›", so a plain navigation link reads as a warning. Log for UI-COHESION-1 (rule (ae): not blocking).

## Acceptance

- The link uses the neutral link style UI-COHESION-1 settles on.
- Guided and Expert shots of the Backup and power card.
