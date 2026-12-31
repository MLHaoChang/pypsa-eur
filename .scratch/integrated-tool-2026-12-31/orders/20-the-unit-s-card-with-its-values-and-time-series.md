# The unit's card with its values and time series

## Order (page lead, 31 December 2026; read on master afd1f0c6; shared rules in `../page-orders.md`)

**Files today:** `layout/PropertiesPanel.tsx` (2,321) and `layout/properties/` (`AssetFields.tsx` 644, `cardKit.tsx` 1,145, `ControlsBlock.tsx`, `RecipeCard.tsx`, `UnitSizeBlock.tsx`, `CarrierPanel.tsx`, `ShuntPanel.tsx`, `AssumedRangeNote.tsx`, `LoadPowerFactorHint.tsx`, `FieldsPending.tsx`), `hooks/useAssetSchema.ts`, `useAssetProvenance.ts`, `components/ProvenanceChip.tsx`, `FieldDrawer.tsx`, `pages/results/asset/`, `pages/TimeSeriesManager.tsx` (opened by "Change" until task 47). Sample: the card of `sample-realistic`.

**New in `views/card/`**

| Part | Props and data | Replaces, deleted in the same slice |
|---|---|---|
| `useUnit` | one unit of task 04: every value with unit, source and default; size per year or "calculated"; capacity of one unit; years; space (task 06); connection (task 07); its series as the engines read them; after a calculation its figures of the chosen year (task 12) | `useAssetSchema.ts`, `useAssetProvenance.ts` |
| `ShortCard` | name, kind, small picture, size in the chosen year, three main values, "Change values"; for a new unit: change values, keep in my plan, do not build this | - (new) |
| `UnitCard` | seven groups in this order: General, Technical, Failures, Cost, Years, Space, Time series; fields from `texts/fields.ts` (task 16), drawn with `ui/Field`; the same part is the Expert properties (no card while they are open) | `PropertiesPanel.tsx`, `layout/properties/`, `FieldDrawer.tsx` |
| `SeriesRow` | name, small chart (thinned, highest and lowest kept), lowest, average, highest, year, origin; click enlarges to year, week, average day, all hours; "Change" opens the editor and returns to the same view, zoom, year and unit; "Same value all year: 30 MW" leads to its input; calculated series apart and marked | the series part of `pages/results/asset/` on the card |
| save | one change at a time through the stored undo of task 09; a typed size sets "fixed"; "Keep in my plan" fixes the size; every change of a result input marks the result out of date (task 12) | the save code of `PropertiesPanel.tsx`, `ControlsBlock.tsx` |

**States:** loading (busy, Save off until the fields are read); value from template, source, assumed, calculated, yours ("Yours, undo"); fault on its field in words; conflict (someone changed it: Reload, asks before dropping edits); view only with the reason; unit added by the calculation; unit outside every period (N15); no lifetime (N21); after a calculation, out of date.

**Tests** (rows V13 to V18): the card shows the same value as the table and the engine's input list for every field of every kind of unit; a change marks the result out of date and one undo restores it; fields the card does not list survive a save; a blanked limit is sent as empty, an unticked switch really clears; percent and per-kW entries are stored as today; no cost is written while units are unknown; per-km values follow the length; a refused value keeps the entry and writes nothing; rows that apply to one kind only (heat, motor start, restart, battery control) show there and never hide a set value; assumed stays marked until typed over; Guided and Expert show the same fields from the same stored value; a series uploaded once reads the same in all four views; "Change" and Back return to the same view, zoom, year and unit.

**Pictures:** short card and full card for a battery, a transformer, a load and a new unit, in each of the four views, both modes, light and dark; each state.

**Slices:** (1) `useUnit`, `ShortCard`, `UnitCard` read-only with all seven groups, about 1,500; (2) editing, save through undo, source marks, reset; deletes `PropertiesPanel.tsx` and `layout/properties/`, about 1,500; (3) kind-specific rows (battery parts, heat, motor, restart, control blocks), about 1,400; (4) `SeriesRow` with enlarge, Change and Back, calculated series, about 1,200. Needs tasks 04, 09, 16 (slice 1) and 18 (slices 1 to 3); slice 4 needs task 12 for calculated series.

**Checked against the redrawn pages (`prototype-v2` and `pictures-v2`, 31 December; not approved yet; the page wins over this order where they differ in look or words):** G02bSite, SiteThree, ExpertModel, Expert3D. Card head: name, kind, one chip ("On the site today" or "New, added by the calculation"). "General" open, then closed Technical, Failures, Cost, Years, Space, Time series. Foot: "Choose from library" (opens order 78 with the band "For: <unit>") and "Remove"; on a new unit "Keep in my plan" and "Do not build this". Expert shows the same card with the technical term in brackets.
