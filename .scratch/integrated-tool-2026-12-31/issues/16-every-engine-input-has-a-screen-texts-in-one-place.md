# Every engine input has a screen; texts in one place

Status: ready-for-agent
Blocked by: 13

Package D1 of `../plan.md`, step 2 of its order. Builder track: **Page frame**. Led by: page lead. Reviewed by: GK app, SP17.

## What

A test that compares the inputs the engines read with the fields on the pages (NOTHING-LEFT-OUT-1). Texts of new pages in one place, English only for now (LANGUAGE-1).

## Done when

The test names the missing inputs of today; each later page package shortens the list to zero.

## Order (page lead, 31 December 2026; read on master afd1f0c6; shared rules in `../page-orders.md`)

**Files today:** the engines' input list `backend/services/integrated_design/inputs.py` and `input_values.py` with `tests/test_integrated_design_inputs.py`; the catalogue (`frontend/src/catalogue/`, `utils/displayedBindingKeys.json`, `layout/properties/modeParity.test.tsx`); texts spread over word files (`pages/hubDesign/*Words.ts`, `plainWords.ts`, `sectionLabels.ts`, `verdictWords.ts`, `components/activityWords.ts`, `utils/figureWords.ts`, `loadGrowthWords.ts`, `seriesSlotWords.ts`) and inside the pages; guards `uiCopyGuard.test.ts` (with its allow list), `plainNames.test.ts`, `catalogueLabels.guard.test.ts`.

**Part 1: the input test (NOTHING-LEFT-OUT-1)**

- The server writes one list of every input an engine reads: key, shape it belongs to (tasks 04 to 11), unit, whether it changes the result. Source: `inputs.py` extended by each engine package (plan rule 10), stored as a generated file like today's `templateParity.generated.json`, with a test that it is current.
- `texts/fields.ts`: every field on a new page is declared once with its input key, its Guided step and Expert section (the columns of `functions.tsv`), label, unit and help line. A page renders fields only from this list.
- `texts/inputsShown.test.ts`: every input of the server's list has a field in Guided and in Expert, in exactly one step (plan rule 9); a field without an input is named too. Today's gaps stand in `texts/inputsMissing.json`; the list may only get shorter, and a page PR removes its entries. Done when the file is empty.

**Part 2: texts in one place (LANGUAGE-1)**

- `texts/en.ts`: every text of a new page by key; pages hold no sentence. The four reliability marks (N24), the source marks and the state words are defined here once and read by `ui/`.
- The word files of today move into `texts/` when their page is rebuilt, key by key, with their parity tests (several compare with server files; the path in the test moves along).
- Guard `texts/noLooseText.guard.test.ts`: no text literal in `ui/`, `frame/`, `views/` and new page folders. `uiCopyGuard`, `plainNames` and `catalogueLabels.guard` get the new folders as roots in the same PR.

**Replaced and deleted:** nothing on screen. `utils/displayedBindingKeys.json` and `modeParity.test.tsx` go when `inputsShown.test.ts` covers what they prove (same field in both modes).

**Tests:** the three named above; one server test that an input added to an engine without an entry in the list fails.

**Slices:** (1) server list, generated file, `fields.ts`, `inputsShown.test.ts` with today's gaps, about 1,200; (2) `en.ts`, the guard, wider roots of the three copy guards, about 800.

**Waits for:** task 13's slice 1. The list starts from `inputs.py` of today and grows with the shapes.

