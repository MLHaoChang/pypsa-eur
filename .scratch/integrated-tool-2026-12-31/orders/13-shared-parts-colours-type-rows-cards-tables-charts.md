# Shared parts: colours, type, rows, cards, tables, charts

## Order (page lead, 31 December 2026; read on master afd1f0c6; shared rules in `../page-orders.md`)

**Files today:** `index.css` (850 lines, tokens of DENSITY-1), `public/brand.css` (234), `components/Kpi.tsx`, `EmptyState.tsx`, `Skeleton.tsx`, `Dialog.tsx`, `ProvenanceChip.tsx`, `CardMeta.tsx`, `components/charts/`, `layout/properties/cardKit.tsx` (1,145), `pages/hubDesign/shared/`. Guards: `theme.contrast.test.ts`, `typeTokens.test.ts`, `colourLiteral.guard.test.ts` (with `colourLiteral.allow.json`), `statusFill.guard.test.ts`, `textColour.guard.test.ts`, `brand.theme.test.ts`.

**Replaced and deleted in this task:** the type and size tokens of DENSITY-1 in `index.css` are replaced by the sizes of `design-rules.md` ("Look"); `typeTokens.test.ts` is rewritten for them in the same PR. Old tokens that old pages still read stay under their names until task 14 to 65 remove the last reader; `ui/oldParts.test.ts` counts them (see `../page-orders.md`). No page is replaced here.

**New parts in `ui/`, each with its props**

| Part | Props (data comes from) | States |
|---|---|---|
| `ClosedRow` | title, summary (main value and "n assumed"), open, onToggle, children | closed, open, with fault, disabled with reason |
| `ChoiceCard` | title, picture, text, selected, onSelect | idle, selected (dark blue outline, white edge), disabled with reason, focus |
| `FigureRow` | up to 3 figures: label, value, unit, period, source mark | value, no value ("not calculated"), out of date |
| `ValueList` and `Field` | label, value, unit, source (yours, source, template, assumed, calculated: Unit shape, task 04), help line, fault text, onChange, onReset | view, edit, fault, read-only with reason, changed ("Yours, undo") |
| `SourceMark` | kind, onOpen (TEMPLATE-LINK-1: it is a button) | five kinds |
| `DataTable` | columns with unit, rows, sort, select, edit cell, paste; row cap with notice | empty, loading, read-only, many rows (1,000 cap as today's `BottomPanel`) |
| `Bars`, `GoalBar` | values with label; goal, before, after, unit (Result shape, task 12) | reached, not reached, not decided, no goal |
| `ChartFrame` | title, period, axes (text 13 px or more), series with carrier colour, empty text | data, no data ("no line for a thing without a value"), loading |
| `StatusWord` | kind: passed, attention, failed, new, out of date; always with a word | five kinds |
| `Button`, `MainButton` | label, onClick, disabled reason | one `MainButton` per screen (red); others neutral |
| `Heading`, `Picture` | text or question; picture from `pictures/` | - |

Guided sizes (44 px, 52 px main) and Expert sizes (30 px, corners 4) come from one attribute on the frame, never from a prop of the part. Dark theme: the same parts.

**Tests:** one per part and state; keyboard (Tab order, Enter and Space, Escape, visible focus); `theme.contrast` extended to every new token pair in both themes; a new guard `ui/onlyTokens.guard.test.ts`: no file under `ui/`, `frame/`, `views/` and new page folders holds a colour, a pixel size or a font; a guard that counts `MainButton` per rendered page (at most one); `colourLiteral.allow.json` gets no new entry.

**Pictures:** one page `ui/Gallery.tsx` (reachable in development only) with every part in every state, Guided and Expert, light and dark, set beside the approved design pages.

**Slices:** (1) tokens, type, `Button`, `Field`, `SourceMark`, `StatusWord`, the two guards, about 1,200 lines; (2) `ClosedRow`, `ChoiceCard`, `FigureRow`, `ValueList`, `Heading`, `Picture`, gallery, about 1,300; (3) `DataTable`, about 1,200; (4) `ChartFrame`, `Bars`, `GoalBar`, about 1,000. Slices 3 and 4 may run beside task 14.

**Waits for:** batch 82 is on master (it changed `index.css`), so only the owner's approval of the design pages.

**Checked against the redrawn pages (`prototype-v2` and `pictures-v2`, 31 December; not approved yet; the page wins over this order where they differ in look or words):** pages G01 to G13 and the library pages. Add to the chart slice the two shared picture parts of VISUAL-INPUT-1: `ValueOverYears` (points, projection line, low-high band, stage years, points can be dragged, table behind) and `SeriesOverTime` (tabs Year, Week, Day, Sorted; small curve for lists); every page and the library use these and no chart of their own. Also seen on all pages: the selected choice has a dark blue outline; a source mark is one of Yours, Template, Source, Assumed, Grid code and is a link to the value's page (order 78 `ValuePage`); closed rows end with "Show all values, N more groups"; a range bar beside a library value. Bands (orange: out of date; grey: view only; blue: opened from a unit) are one part `Band`.
