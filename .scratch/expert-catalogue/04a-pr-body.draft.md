Part of `.scratch/expert-catalogue/issues/04-canvas-plugin-contract.md` (slice **04a**: visuals + glyphs + SLD, per the issue's PR-SIZE-1 split; 04b follows with map + 3D + lens).

## Changes proposed in this Pull Request

**`canvas/visuals.ts` (issue item 1).** `assetVisual(typeId, view, state, component?)` returns `{glyph, colourToken, colour, size, ports, stroke, ring, candidateBadge}` from the catalogue's asset types (`icon`, `symbols.sld|map`, `ports`, `colour`), falling back to the category token and the fallback glyph. States: selected (2 px ink ring + accent halo, CV2), candidate (dashed + "+" badge; solid once a solve builds it, grey border if not), out of service (hatched). `readToken()` reads a CSS variable for code that cannot use `var()`; it is cached per `data-theme`. The canvas root loads the types with `useAssetTypes()`, and nodes subscribe with `useAssetTypesVersion()`, which needs no query client. `CatalogueAssetType` is widened with the fields the backend already sends.

**`canvas/glyphs/` (item 2).** This is the closed `GLYPHS` record: the palette glyphs (moved from `layout/paletteIcons.tsx`) plus the new IEC glyphs `tap_transformer`, `shunt`, `series_reactor` and `switch`. The transformer was already the IEC two-circle glyph. `glyphIds.json` lists the set. A vitest pins `GLYPHS` to that list, and `backend/tests/test_catalogue_glyphs.py` pins every catalogue `icon` / `symbols` id to it. The palette and `utils/assetTypeIcon.tsx` draw from it.

**Tokens (`index.css`).** There is one `--color-asset-<type>` per catalogue type. A type with one carrier aliases that carrier's token, so gensets take the gas blue (CV1). The others get light/dark pairs. The PR also adds the `--color-asset-category-*` defaults; voltage-band, snapshot-flow, overlap and Link AC/EV tokens; and the state tokens hatch, halo and unbuilt.

**SLD (item 3).** Asset nodes and grouped bubbles draw through `assetVisual`. A bubble draws as the type its members match (`groupTypeId`), so the SLD's own category SVGs and `CATEGORY_CONFIG`/`H2_NODE_COLORS` are gone and the palette glyph shows everywhere. Multi-port nodes get one handle per port (declared side, else left/right/bottom/top), and their bus edges land on them. `CARRIER_BUS_COLORS` (unused) is deleted, and `CARRIER_LINK_COLORS` / `FALLBACK_COLORS` hold token names. Every hex literal in `TopologyCanvas.tsx` and `topology*.ts` is replaced; `${hex}NN` alpha suffixes become `color-mix` via `tint()`. Group-bubble carrier pills go from 7 to 9 px (CV4, DENSITY-1 floor).

**Tests.** `canvas/visuals.test.ts`, `canvas/glyphs/glyphs.test.tsx`, `topologyAssets.test.ts` (tokens, candidate/out-of-service flags, port handles, `portSides`, `groupTypeId`), and `TopologyCanvas.assetnode.test.tsx` (token border, ink ring, dashed/badge/built/unbuilt, hatch, one handle per port). `chartThemeTokens.test.ts` widens with a no-hex guard over `pages/TopologyCanvas.tsx` + `pages/topology*.ts` (comments stripped), and the link table is pinned to carrier tokens.

**Shots** (no solve: a project from `eh_datacenter` with one generator switched off and one storage unit made extendable; solved: `scripts/ui-cohesion-shots.mjs` CANVAS=1 + overlay):
- `.scratch/expert-catalogue/shots/04a/sld-{guided,expert}-{light,dark}[-selected].png`: gensets gas-blue, `genset_1` hatched, `ups_battery`/`bess_new`/`genset_new` dashed with "+", selection ring.
- `.scratch/expert-catalogue/shots/04a-solved/sld-{guided,expert}-{light,dark}-solved-overlay[-selected].png`: after the solve, `genset_new` built (solid, no badge) and `bess_new` not built (grey dashed); loading overlay on.
- `.scratch/expert-catalogue/shots/04a-solved/datacenter-expert-{light,dark}-canvas*.jpg`: harness canvas states, including satellite/hybrid/3D, which are unchanged in 04a.

**Review fixes (mp-code-review).** The map waypoint ring used `${color}66` on a link colour that is now a token, so it now uses `tint()`. Colours are re-derived when the asset types load. Port handles re-measure on change (`useUpdateNodeInternals`). Hex asset tokens are also declared on brand-light surfaces.

**Left for 04b (named, not done here):**
- map markers, 3D, `readToken` consumers;
- the palette tile through `assetVisual` (today it draws the same glyph by palette id, with no colour);
- the shared legend and empty state;
- the Assumed dot and needs-input triangle;
- the lens and its "Showing for" chip;
- `CanvasResultsContext` bands on tokens;
- `utils/assetTypes.ts` on the catalogue (its hex `TYPES` colours still feed map/3D/legendFor until then, so CV1 holds in the SLD only for now);
- the plug-in fixture test;
- widening the hex guard to MapCanvas/SiteCanvas/site3d.

Other gaps and risks:
- Grouped bubbles do not show candidate or out-of-service, because a bubble aggregates many assets.
- `AssetVisual.size` sizes the glyph box, not the glyph (glyphs are fixed 14/15 px). Bubbles therefore draw the 15 px palette glyph where the old SLD SVG was 18 px.
- The hatch and halo derive their light/dark pair from `color-mix` with the theme's text and accent rather than from explicit hex pairs.

## Checklist

**Required:**
- [x] Changes are tested locally and behave as expected.
- [x] Code and workflow changes are documented.
- [x] A release note is added as a new file under `doc/release-notes.d/` (see its `README.md`); `doc/release_notes.md` is not edited directly.
- [x] The description is human-written and any AI-generated content is marked. (AI-generated: written by Claude Code.)

Session: session_01G7qCunb484JTJkAXj9pkxz

🤖 Generated with [Claude Code](https://claude.com/claude-code)

https://claude.ai/code/session_01G7qCunb484JTJkAXj9pkxz
