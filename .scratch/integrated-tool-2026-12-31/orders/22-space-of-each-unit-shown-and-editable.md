# Space of each unit shown and editable

## Order (page lead, 31 December 2026; read on master afd1f0c6; shared rules in `../page-orders.md`)

**Files today:** `site3d/footprints.ts` (one typed total width and depth per unit; does not grow with the capacity and turns the model into a plain block), `site3d/fit.ts` (adds up the land and compares it with the plot), `site3d/assetLibrary.ts` (unit sizes per kind, without source, not changeable), `site3d/sizing.ts`, `capacity.ts`, `layout.ts`, `placementCheck.ts`, their tests (logic, kept); the footprint field in `layout/properties/` (gone with task 20).

**New**

| Part | Props and data | Functions | Replaces, deleted in the same slice |
|---|---|---|---|
| `views/space/useSpace` | per unit and year, from the server: number of units (capacity ÷ capacity of one unit, rounded up; Unit shape, task 04), space needed (units × (unit + free space), in rows; space table, task 06), space set aside (as needed, or the user's figure or drawn area), space used; per site and year: used, set aside and free in hectares and percent; units away from the site on their own plots; roof solar takes no land | N02, N01 (shown) | the sums of `fit.ts` on the page side, `footprints.ts` |
| group "Space" on the card (`views/card/`, task 20) | width, length, height of one unit, free space around it, space set aside; each with source ("Assumed" without one) and back to its default; a total typed in an existing project stays as "space set aside" | N02 | the footprint field of today |
| `SpaceTable` (closed row on step 7 and Expert "Network: limits") | every kind of unit: units, needed, set aside, used per year; sorted by what takes most | N01 (shown) | - (new) |
| in the views | Site plan and 3D draw each unit from these figures, scaled with the number of units of the chosen year, so the slider shows the site filling up; needed less than set aside is shown as a reserved area; set aside less than needed gets a note with both figures | N02 | the block fallback of `footprints.ts` |
| area inputs | area for new equipment (hectares, percent or drawn; several areas), margin, land price: the fields exist in `texts/fields.ts` but are shown only when task 40 is on master; until then the space is shown and no figure of the calculation changes | N01 (inputs, with task 40) | - |

**States:** space from the default table (assumed, counted); changed by the user ("Yours, undo"); set aside less than needed; unit away from the site; roof solar; a unit without a place yet; site with no boundary (space per unit shown, no percent); several years; after a calculation with new units; view only.

**Tests** (V11, and the acceptance of ASSET-SPACE-1): doubling a battery doubles its units and its space in map, plan and 3D; a changed container size changes all three and the table; going back restores the default exactly; the picture's area equals the table's figure for every kind of unit; a typed total of an old project reads as "space set aside" and changes no model; roof solar adds no land; the page computes no area (figures equal the server's); without task 40 no input of the calculation changes when space is edited, with it the result is marked out of date.

**Pictures:** the group "Space" on the card; the table; a site in 2027, 2030 and 2035; set aside less than needed; both modes and themes.

**Slices:** (1) `useSpace`, the group "Space", `SpaceTable`, about 1,300; (2) models drawn from the figures per year, reserved areas, notes; deletes `footprints.ts`, about 1,100; (3) the area inputs switched on, together with task 40's merge, about 500.

**Waits for:** task 19 (`Scene`), task 06 (space table), task 20 (card), task 04. Slice 3 for task 40.

**Depends on the owner's approval of the redrawn pages:** how reserved and used space are drawn, and where the table stands. The figures, their one source and "follows the size of each year" do not.

**Checked against the redrawn pages (`prototype-v2` and `pictures-v2`, 31 December; not approved yet; the page wins over this order where they differ in look or words):** SiteThree (row "Space" open) and ResultArea. Fields: Width of one unit, Length of one unit, Height, Free space around, Space set aside, then the computed "Space needed in <year>" and "Number of units". On the result the row "Space" has one bar per unit and, when exceeded, the box "Area exceeded by 7 %, within your margin of 10 %" with what takes the most space and what would help.
