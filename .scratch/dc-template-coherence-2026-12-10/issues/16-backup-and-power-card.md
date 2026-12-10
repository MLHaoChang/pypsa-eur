<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# One "Backup and power" card in §5 Assets & sizing

Status: ready-for-agent
Type: enhancement
Model: Sonnet. Review: UX.
Size: M
Confidentiality: SAGC-1. Public standards and generic engineering only.
Parent: `../README.md` verdict row 2, stall S11; owner decision DC-COH-D2 (a), 2026-12-10.

## Problem

Backup mode and power architecture are set in the create form, Guided §5 and Expert §8 Grid study. The backup requirements (ride-through, UPS bridge, fuel autonomy, generator redundancy) show in four places with two word sets: Guided §5, Guided §8 island card, the Expert Capacity bounds header and Expert Grid study.

## Acceptance criteria

- [ ] Guided and Expert §5 show one "Backup and power" card: backup mode, power architecture and the four backup requirements, each tagged "Assumed" with its source. Expert shows every field.
- [ ] The card shows the reliability goal read-only with "Set in Goal ›", since it drives backup sizing.
- [ ] Expert §8 Grid study keeps the assessments (backup proof, intent comparison) and replaces its editors with "Set in Assets & sizing ›". The Guided §8 island card and the Capacity bounds header show read-only lines with the same link.
- [ ] One word set for the four requirements across the card, the read-only lines and the chat tool results, with a parity test.
- [ ] One entry point per feature (UX rule): no second editor for these fields remains.
- [ ] Shots of §5 and Grid study, Guided and Expert, light and dark, both templates.

## Likely files

`frontend/src/pages/hubDesign/SectionView.tsx`, `frontend/src/pages/DcBackupSection.tsx`, `frontend/src/pages/DcArchitectureSection.tsx`, `frontend/src/pages/CampusElectricalPanel.tsx`, `frontend/src/pages/CapacityBoundsEditor.tsx`, `frontend/src/pages/hubDesign/cards/GoalCard.tsx`.

## Coordinate with

05 removes backup mode and architecture from the create form. 12 adds the CCGT, SCGT and fuel-cell candidate toggles to this card. DC 13 S2 puts its Guided cooling-plant block in §5 right after the backup-architecture fields; this card keeps that block, and its "Open in Expert" anchor, in place.
