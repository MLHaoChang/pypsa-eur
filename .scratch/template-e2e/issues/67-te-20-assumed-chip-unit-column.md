<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 67 — DC set-up: the Assumed chip after "MW" sits out of line

Status: done
Model: claude-sonnet-5-5
Review: UX
Blocked by: none
Size: S
Impact: low
Templates: eh_datacenter(+staged) (DC set-up IT load, PUE and critical share rows)
Found by: UX 36 review of #2176 (te 20 slice 2), 2026-12-01; not blocking

## What

In `DcSetupFields.tsx` the bare Assumed chip follows the value's unit. The IT-load rows end in "MW" and the PUE and share rows have a shorter or no unit, so the chip on the IT-load rows sits further right than the chips below it.

## Suggested fix

Give the unit a fixed-width slot so every chip in the panel starts in the same column.

## Outcome

Done: the MW unit and an empty slot on the PUE and share rows share a `w-8` slot, so every chip starts in one column.
