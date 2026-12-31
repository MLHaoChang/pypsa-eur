# Files for the grid operator

Status: ready-for-agent
Blocked by: 56

Package C4 of `../plan.md`, step 5 of its order. Builder track: **Grid hand-over**. Led by: page lead. Reviewed by: GridSpine, SP18, Design check.

Build order (files, slices, tests): `../orders/59-files-for-the-grid-operator.md`; rules for all pages: `../page-orders.md`; tests the pages replace: `../tests-replaced.md`.

## What

PSS/E and PowerFactory cases, operator comments, compliance pack, frozen study data.

## Done when

The exported case opens in a check reader and carries the taken design.

## Functions (11, `../../one-template-2026-12-30/functions.tsv`)

- C47: Download study-chain handover files and upload data request
- F46: Download PSS/E study cases per island critical hour
- F47: Assign dynamic models to units for the export
- F49: Download PowerFactory study cases
- F50: Pick a design and download its control settings sheet
- F51: Track grid-code deliverables and their status
- F52: Track data needed per deliverable
- F53: Freeze the study data used for a deliverable
- F54: Log and answer grid operator comments
- F55: Build and download the grid compliance report pack
- F66: Download PSS/E handoff bundle for a critical hour
