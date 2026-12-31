# Guided steps 4 and 5: needs, products, growth

## Order (page lead, 31 December 2026; read on master afd1f0c6; shared rules in `../page-orders.md`)

**Files today:** `pages/hubDesign/cards/DcLoadCard.tsx`, `DcLoadForm.tsx`, `DcSetupFields.tsx`, `LoadSettingsForm.tsx`, `useDcLoadInputs.ts`, `pages/hubDesign/dcLoadForm.ts` (read-only IT load of the staged data centre at lines 153 and 207), `dcCardWords.ts`, the load part of `GenericSiteForm.tsx`, `pages/LoadProfileManager.tsx`, `utils/loadGrowthWords.ts`, carriers in `layout/properties/CarrierPanel.tsx`, the load and demand-response fields of `PropertiesPanel.tsx` and `pages/results/investment/ContractsEditor.tsx`.

Each step is one page under `pages/guided/`, drawn with `ui/` parts from the fields of `texts/fields.ts` (task 16): one question as heading, the four or five values that matter in view, the rest in closed rows whose summary names the main value and "n assumed". A value shows its source mark; the step list shows "looked at" and "n assumed". The Expert side of the same fields is tasks 60 to 62.

| Step | Heading | In view | Closed rows | Functions | Replaces, deleted in the same slice |
|---|---|---|---|---|---|
| 4 Needs and products | "What does the site need, and what does it make?" | one row per need and product from the Need shape (task 10) in the template's own words and units: highest load or output today, needed or produced, must stay on or not; "Add an energy type or product" | per need: what happens if it is missed (cost, make-up period), shiftable or sheddable share with its contract, critical parts; energy types with unit, energy content and CO2; the data centre's IT load, changeable in every template | A12, A16, A20, C08, D38, D62, E16 | `DcLoadCard.tsx`, `DcLoadForm.tsx`, `DcSetupFields.tsx`, `LoadSettingsForm.tsx`, `dcLoadForm.ts` |
| 5 Growth | "How does it grow?" | per need and per interval between two expansion years: stays the same, grows evenly, percent a year, own values; a small chart of the path over all years, with the hardest year of each stage marked (task 33) | own values typed or uploaded; the same for products (contract to fulfil or upper limit) | B08, B12, N07 | the growth helper of `GenericSiteForm.tsx`, the growth rows of `ModelHorizon` already gone with task 45 |

The goal of each need is set in step 9 and only shown here with a link; the shape of a need over the hours is step 6 (task 47), opened from the need's row.

**States:** one need; several energy types; a need without a size (blocks Calculate, named on the check page); growth "stays the same" (no chart needed, one line); falling load (hardest year is the first, said); own values that miss a year (named); a new energy type that later steps have not yet seen (they show it by themselves); view only.

**Tests** (G2): 30 MW today and 100 MW in 2050 with years between is entered and is what the engine reads (compared with the server's input list); "stays the same" gives today's figures exactly; the IT load of a staged data centre can be changed; a need added here appears in steps 6, 9 and on the result without another action; only set values are sent; a missed size is refused on its field; percent and even growth draw the same path the server returns (the page computes nothing); any change marks the result out of date.

**Pictures:** steps 4 and 5 for data centre, hydrogen hub and your own site (hospital with heat); the growth chart with four kinds of growth; each state; both themes.

**Slices:** (1) step 4 with needs, products and energy types; deletes the data-centre load cards, about 1,400; (2) step 5 with the path chart, about 1,100; (3) demand response, critical parts and missed-need rows, about 900.

**Waits for:** task 45 (shell), task 10 (Need shape), task 33 (growth and hardest year in the engine), task 36 (any energy type). Step 4 for electricity only can be built on task 10 alone.

**Depends on the owner's approval of the redrawn pages:** the look of a need's row and of the growth chart, the wording of the four kinds of growth. Fields and their step do not.

**Checked against the redrawn pages (`prototype-v2` and `pictures-v2`, 31 December; not approved yet; the page wins over this order where they differ in look or words):** G03Needs, NeedsDataCentre, G04Growth. Step 4: one table Name, Kind, Today, Unit with needed / made, "Add a need or product", closed rows "What must stay on", "May be moved or switched off for money" and the template's own rows (Data centre, Cooling plant, Making products). Step 5: per need a drop-down "Growth" and one bar per year with a number box and the sum "in all". VISUAL-INPUT-1 asks for a curve per energy carrier with points that can be dragged; the page draws bars with boxes: the owner's approval decides, both use `ValueOverYears`.
