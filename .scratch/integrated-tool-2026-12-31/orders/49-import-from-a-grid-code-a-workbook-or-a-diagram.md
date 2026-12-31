# Import from a grid code, a workbook or a diagram

## Order (page lead, 31 December 2026; read on master afd1f0c6; shared rules in `../page-orders.md`)

This task has no function list of its own (IMPORT-1). Its doors are in other orders: 42 (`FromFile`: workbook, model, project file), 45 (step 3: from a list, a datasheet, a picture of a diagram), 51 (step 11: grid code), 48 (step 8: tariff or contract from a PDF). This task builds the one shared part they all use, and the two imports that fill many steps at once: a filled workbook and a grid code.

**Files today:** `components/workbook/` (`WorkbookImportDialog.tsx`, `ModelImportDialog.tsx`, `ModelSuggestions.tsx`, `WorkbookReport.tsx`, `WorkbookChatCard.tsx`, `workbookWords.ts`), `components/EquipmentTableImport.tsx`, `ImportGeometryDialog.tsx`, `pages/CampusGridCodeSection.tsx` (595: upload, extract, confirm), `hooks/useWorkbookImport.ts`, the PDF fill of `pages/results/investment/TariffBuilder.tsx` and `ContractsEditor.tsx`, the assistant's file cards (task 24 `Files`), the server's import routes (unchanged).

**New in `imports/`**

| Part | Props and data | Replaces, deleted in the same slice |
|---|---|---|
| `FoundValues` | the one confirmation list: for each value found its field (name from `texts/fields.ts`), the value with unit, the value it would replace, and where it was found (file, sheet and cell, or page with the quoted passage); tick per row, "tick all of a group"; rows that could not be matched listed apart with the reason; nothing is written before Apply, and Apply sends exactly the ticked rows and the preview it showed | `WorkbookReport.tsx`, `ModelSuggestions.tsx`, the preview parts of the dialogs |
| `ImportWorkbook` | a filled workbook into an open project: counts per step, assumptions, unmapped rows, then `FoundValues` grouped by step; a cost column asks for currency and money year | `WorkbookImportDialog.tsx` |
| `ImportGridCode` | a grid code as PDF or template: each limit with clause, page and quote, to confirm one by one or all; unconfirmed limits stay marked and block the grid checks unless allowed (rule of step 11) | the extract and confirm part of `CampusGridCodeSection.tsx` |
| `ImportDiagram` | a picture or file of a single line diagram: the units and connections read from it, shown on the Diagram view as a proposal beside the list; accept all, some, or none | `ModelImportDialog.tsx` diagram part |
| `ImportList` | equipment list or datasheet for one or many units | `EquipmentTableImport.tsx` |

After Apply every imported value carries the source mark "Source" with the file's name and place; one undo of task 09 takes the whole import back. The assistant's file cards use `FoundValues` too (the same rows, the same Apply).

**States:** reading the file; nothing found; some rows unmatched; a value that would replace one the user typed (shown as old and new, unticked by default); file damaged, too large or of the wrong kind (refused with a plain reason, nothing changed); file changed since the preview (preview void, read again); import over unsaved work (asks first); view only.

**Tests** (S3, G8): a damaged file changes nothing; nothing is overwritten silently (a typed value is replaced only if its row is ticked); every value shown names its place in the file; Apply writes exactly the ticked rows and one undo restores all; a changed file voids the preview; an imported value shows the source mark with the file; a limit from a grid code is used only after it is confirmed; a file that contains instructions changes nothing and starts nothing (Security's case, with the assistant's file path too); the result is marked out of date after Apply.

**Pictures:** `FoundValues` for a workbook, a grid code and a diagram; unmatched rows; a refused file; both modes and themes.

**Slices:** (1) `FoundValues` and `ImportWorkbook`; deletes `WorkbookImportDialog.tsx`, about 1,400; (2) `ImportGridCode`, about 1,200; (3) `ImportDiagram`, `ImportList`; deletes `ModelImportDialog.tsx`, `EquipmentTableImport.tsx`, about 1,400. Security reads every slice.

**Waits for:** task 45 (step 3) and task 47 (series from a workbook), task 16 (`texts/fields.ts`), task 09 (undo). `FoundValues` alone can be built after task 13.

**Depends on the owner's approval of the redrawn pages:** the look of the confirmation list and of the diagram proposal. "Shown with its place, confirmed before use, nothing overwritten silently" does not.

**Checked against the redrawn pages (`prototype-v2` and `pictures-v2`, 31 December; not approved yet; the page wins over this order where they differ in look or words):** GridCode, BringIn, SiteRead, LibraryAdd. One page "Fill from a file" with eight kinds: Workbook, Grid code, Hourly or weekly data, Contract or tariff, Data sheet, Network, Project or folder, Results of another program. `FoundValues` has the columns Use, Value, In the file, Where (page or sheet and passage), In the project now; the red button counts ("Use 4 values"). The library's "Add your own" uses the same table with Read and Passage.
