<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Canvas follow-ups from exp-cat 04 (04b #2223, 04c)

Status: needs-triage
Type: task
Source: the "Skipped" list in the #2223 body (exp-cat 04b) and the 04c PR body
Parent: [04-canvas-plugin-contract.md](04-canvas-plugin-contract.md)

## What is left

From #2223 (04b):

1. 3D: `symbols.site3d` → `APPEARANCE` lookup (`site3d/assetLibrary.ts`, `site3d/layout.ts`), with the category block + glyph label fallback for catalogue-only types (issue 04 item 5). Today those types draw as their class's generic block in 3D.
2. The palette still comes from `layout/paletteData.ts`, not the catalogue's `palette` field, so a new type gets a tile only once that moves.
3. No pin yet that every catalogue colour token (`--color-asset-*`) is declared in `index.css`; an undeclared one draws as an unresolved `var()` (DOM) or grey (3D).
4. The type match rules come from `utils/assetTypes.ts` (pinned to the server by `assetTypes.parity.test.ts`), not from the catalogue payload.
5. `utils/themeColour.ts` (`DARK_HEX`, `canvasHex`, `themed`) has no production caller; delete it with its tests.
6. Map and SLD Storage and Load bubbles draw as `bess` / `load` (or the H₂ types) through `groupTypeId`, not per carrier.

From 04c:

