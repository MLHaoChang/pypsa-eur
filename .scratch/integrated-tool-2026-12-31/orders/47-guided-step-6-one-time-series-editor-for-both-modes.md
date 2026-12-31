# Guided step 6: one time series editor for both modes

## Order (page lead, 31 December 2026; read on master afd1f0c6; shared rules in `../page-orders.md`)

**Files today:** `pages/TimeSeriesManager.tsx` (2,491), `pages/LoadProfileManager.tsx` (390), `pages/ProfileStudioSection.tsx` (333), `components/series/` (`SeriesKit.tsx` 712, `SeriesEditor`, `LoadSeriesEditor`, `AvailabilityEditor`, `DefaultsReview`, `ProfileCompare`, `RenewableReadiness`, `RenewableTuner`, `WeatherBar`, `useSeriesFields.ts`, `renewableGeneration.ts`), `utils/seriesSlotWords.ts`, the series hooks of `PropertiesPanel.tsx`, `pages/results/investment/DayAheadPrices.tsx`, `CaisoOasisPrices.tsx` (price series, their fetch stays in task 48).

**One editor in `series/`, for both modes, opened from step 6, from the card (task 20) and from every field that is a series**

| Part | Props and data | Functions | Replaces, deleted in the same slice |
|---|---|---|---|
| `SeriesList` (step 6: "How does it change over the hours?") | every series the engines read, from the server's input list (task 16), grouped: needs and products, sun and wind, temperature and inflow, prices, outages and maintenance; each with origin, small chart, lowest, average, highest; single or summed view | B16, A28 | the list part of `TimeSeriesManager.tsx` |
| `SeriesEditor` | one series: chart by year, week, average day, all hours; origin (generated, market data, own file, library, fixed value); step (hourly, daily, weekly, monthly, yearly, flat; with or without keeping the hourly shape: Time step shape, task 08); all years or from one stage on; scale; single hours by hand; back to the template | B21, B22, B33, B34, H70 (shown; set in task 48) | `components/series/SeriesEditor.tsx`, `SeriesKit.tsx`, `LoadSeriesEditor.tsx`, `AvailabilityEditor.tsx` |
| `Upload` | one file or many columns; a fill-in template to download; receipt with old and new, unknown columns and reasons; choice of sheet and columns (A69's missing place); meter file for one load; metered history | B17, B18, B19, B20, B25, E10 | the upload part of `TimeSeriesManager.tsx` |
| `Generate` | the generator's own parameters with source: simple profile, archetype, wind and solar per plant (ready or what is missing), turbine and panel settings, inflow, typed points; preview, then Apply with exactly the previewed settings | B23, B24, B31, B42, B43, B44, B45 | `LoadProfileManager.tsx`, `ProfileStudioSection.tsx`, `RenewableReadiness.tsx`, `RenewableTuner.tsx` |
| `Pending` | profiles waiting and jobs queued; compare with the current one; apply one or several; "regenerate the ticked rows" (B39's missing place); defaults for everything after review; confirm the source of series without a record | B35, B36, B37, B38, B39, B40 | `DefaultsReview.tsx`, `ProfileCompare.tsx` |
| `FastTrace` | analyse a fast power trace and mark storage for smoothing | B47 | the trace part of `LoadProfileManager.tsx` |

Opened from a view or a card, Back returns to the same view, zoom, year and unit (SERIES-FROM-VIEWS-1).

**States:** flat value ("Same value all year: 30 MW"); no series yet; generated, uploaded, market data, library; pending beside current; a measured series (never generated over); plant not ready (named with the fix); file refused (why, and the template offered); a step coarser than the data (energy kept, the original kept); job running; view only; the data centre's set-up owns its load (no own picker).

**Tests** (G5): a series entered once shows the same in Guided, Expert, the card and the engine's input; every series of the server's list has a row, and none is missing; an upload shows old and new before it is used; Apply uses exactly the previewed settings and a changed setting voids the preview; a measured series is never generated over; a refused file writes nothing; changing the step keeps the energy and the original hours; Back returns to the same view and unit; no raw attribute name on screen; any change marks the result out of date.

**Pictures:** list and editor in both modes, light and dark; the four chart views; upload receipt; generator with preview; pending against current; each state.

**Slices:** (1) `SeriesList` and `SeriesEditor` read and edit; deletes the list and editors of today, about 1,500; (2) `Upload`, about 1,300 (Security: upload); (3) `Generate` for loads and simple profiles, about 1,300; (4) `Generate` for wind, solar, inflow, typed points, about 1,400; (5) `Pending`, `FastTrace`; deletes `TimeSeriesManager.tsx`, about 1,200.

**Waits for:** task 14, task 08 (time step), task 16 (the server's input list). It does not wait for the other steps; until task 45 the old Guided page opens it.

**Depends on the owner's approval of the redrawn pages:** the look of the list and of the editor, where origin, step and scale stand. What the editor must offer does not (TIME-SERIES-1: at least what today's generators, uploads, refinements and comparisons offer).

**Checked against the redrawn pages (`prototype-v2` and `pictures-v2`, 31 December; not approved yet; the page wins over this order where they differ in look or words):** G05Profiles, MonthlyValues. List of series with small curves (groups Needs and products, Weather), one chart with tabs Year, Week, Day, Sorted and Average / Highest / Lowest; fields Shape, Highest value, Always needed, Weekend, Difference summer and winter, Random changes, Holidays; "Own file", "Monthly values" (a page of twelve bars with boxes and "Use these values"), "From library".
