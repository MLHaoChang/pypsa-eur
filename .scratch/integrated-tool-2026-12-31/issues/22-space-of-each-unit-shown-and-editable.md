# Space of each unit shown and editable

Status: ready-for-agent
Blocked by: 19, 06

Package D3 of `../plan.md`, step 3 of its order. Builder track: **Views**. Led by: page lead. Reviewed by: GK app, SP17 (second pass), Design check.

Build order (files, slices, tests): `../orders/22-space-of-each-unit-shown-and-editable.md`; rules for all pages: `../page-orders.md`; tests the pages replace: `../tests-replaced.md`.

## What

Needed, set aside and used per year. The inputs of the area limit appear only with B8. From GK A2 on task 06: the fit check in `site3d/fit.ts` ignores the free space round units; it must count it.

## Done when

Changing the size of one unit changes area, picture and table.

## Takes in

ASSET-SPACE-1

## Functions (2, `../../one-template-2026-12-30/functions.tsv`)

- N01: Area for new equipment and margin; used, set aside and free area; land price
- N02: Space of one unit: width, length, height, free space
