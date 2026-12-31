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


7. The needs triangle, the Assumed dot and the lens dimming mark assets only. Buses, lines and transformers on the SLD and the map carry no state marks yet (3D marks every placed object).
8. The canvases' needs count applies `reveal_when` but not the panel's `DRAWN_BY_CARD` or the heat/steam level rules, so a field a card draws for itself, or a level the template hides, can still raise a triangle the panel would not.
9. The minimap steps aside from the legend by width only; a tall open legend on a short canvas can still overlap it.
10. The lens chip on each legend only clears the lens. The lens is chosen in the panel; there is no picker on the canvas.
11. The Assumed dot reads `GET /network/assumed_fields` on every edit-counter move; a very large network re-reads the whole list on each edit. Fine at today's sizes; batch or diff it if a network grows past a few thousand stamped assets.
12. Chat cannot list every asset holding Assumed values at once (it reads one asset's provenance at a time). `GET /api/network/assumed_fields` is held here (`held-by-spec` in the route-parity fragment `claude-exp-cat-04c-legend-empty-lens.json`) until a read tool serves it, with the not-via-chat entry `assumed_values_network_wide`.
13. Issue 04 item 8, not built in 04c: result overlays do not declare their function, so a lens neither picks nor hides an overlay; and snapshot captions (canvas exports) do not name the lens in force.
14. 04c shots: the SLD auto-layout can place a Link node under a bus node (`hp_blocker` under `dc_mv` in the "04c marks" project), hiding its triangle; at 1280×800 with a lens on, the SLD legend runs under the Results pill and the map and 3D legends need scrolling to reach the state rows; the SLD "No buses yet" card touches the legend's bottom-right corner; the 3D hover label can sit under the Map/Generate overlay card.
15. Marks on Links drawn as map lines: the map marks only its bubbles (generators, loads, storage, stores), so a Link that blocks a run raises no map triangle or legend row (the SLD marks it when it is a node). Draw the mark on the line with item 7.
16. Chat cannot read or set the unit size of a plant that the asset form shows (#3377). `GET /api/simulation/unit_size/{component}/{name}` and `PUT /api/simulation/unit_size/{component}/{name}` are held here (`held-by-spec` in the route-parity fragment `claude-plant-of-several-units.json`) until a tool serves them. What to build: `.scratch/engine-check-2026-12-22/issues/e4-56b-set-the-unit-size-in-chat.md`.
