# Page frame: step list, header, mode switch, undo, lock

Status: ready-for-agent
Blocked by: 13, 09

Package D1 of `../plan.md`, step 2 of its order. Builder track: **Page frame**. Led by: page lead. Reviewed by: GK app, SP17 (second pass), Design check.

Build order (files, slices, tests): `../orders/14-page-frame-step-list-header-mode-switch-undo-lock.md`; rules for all pages: `../page-orders.md`; tests the pages replace: `../tests-replaced.md`.

## What

Step list at the side with finished groups folded (one button where it does not fit), Guided and Expert, saved state, undo button, edit lock, interrupted save, search, shortcuts, the assistant's place.

## Done when

Opening, saving, undo and a second user on the same project work in the frame.

## Takes in

END-TO-END-1

## Functions (11, `../../one-template-2026-12-30/functions.tsv`)

- A35: Undo the last model changes
- A84: Warn that a save was interrupted
- G68: Undo last change
- G69: Confirm before a save removes stored results (or save as)
- H09: Save project
- H10: Autosave every 5 minutes and reload from disk
- H12: Edit lock so two people do not overwrite
- H75: Command palette: search commands, projects, parameters
- H76: Switch Guided/Expert, theme and density
- H79: Main sidebar: step sections and recent items
- N13: Keyboard shortcuts
