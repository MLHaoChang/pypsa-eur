# Expert: diagram, tree and properties

## Order (page lead, 31 December 2026; read on master afd1f0c6; shared rules in `../page-orders.md`)

All but four of this task's 57 functions are also in tasks 45 and 48: their fields, parts and tests are built there (and in tasks 18 to 20 for views and card). This task builds the workbench around them and the four that are Expert only (A37, A38, F03, H78).

**Files today:** `App.tsx` Expert layout, `layout/Sidebar.tsx` Expert sections and `layout/sidebar/` (moved or gone with task 14), `layout/BottomPanel.tsx` (1,753: asset tables with keyboard editing and paste), `components/StatusBar.tsx` (231), `pages/CampusElectricalPanel.tsx` (1,471), `pages/CampusFileForm.tsx` (form or text of the electrical plant), `pages/CampusModelAssignment.tsx`, `layout/Palette.tsx` (moved by task 14, replaced by task 18's `AddUnit`), `pages/IssuesPanel.tsx` (gone with task 52), `layout/dockAutoCollapse.ts`.

**New in `pages/expert/`**

| Part | Props and data | Functions | Replaces, deleted in the same slice |
|---|---|---|---|
| `Workbench` | fixed areas: toolbar on top (one row: view, year, add, undo, "Show", Calculate always there), tree on the left, the main view in the middle (the four views of tasks 18 and 19), properties on the right (`views/card/UnitCard` of task 20; no card while they are open), table and messages below, status bar; table and properties can be closed; the assistant in its reserved place | - | the Expert layout of `App.tsx`, `StatusBar.tsx` |
| `Tree` | five groups from `frame/steps.ts`: Network, Inputs, Limits, Studies, Results; under Network every unit by kind; selecting in the tree, the view or the table selects everywhere (`views/viewStore`) | - | what is left of the Expert `Sidebar.tsx` |
| `UnitTable` (`ui/DataTable`) | all units of a kind with every field of the card as a column, from the Unit shape (task 04): browse, sort, search, range select, edit a cell, fill down, paste a block (refused as a whole on one bad cell), confirm over 200 rows, 1,000-row notice | A37, A38 | `layout/BottomPanel.tsx` |
| `Messages` | findings of the server's check and of the last calculation; each names its element and opens it | - | the messages part of `BottomPanel.tsx` |
| free modelling | add, connect, duplicate, delete any element or busbar; paste or drag new units onto the view; undo of task 09 | H78, and A01 to A15, A34 with tasks 18 and 45 | - |
| `PlantText` | the electrical plant as a form and as text: text view, editable source of each value, switches (F03's place); a refused line shows on its line and writes nothing | F03 | `CampusFileForm.tsx`, `CampusElectricalPanel.tsx` input part |

Under "Network" the tree offers what Guided steps 1, 3 and 7 hold, with the same fields: place, site type, grid connection, grid code, existing units, units on offer with limits per year, data-centre architecture and cooling, equipment library, cost table (rule 12 of `../page-orders.md`).

**Where each shared function goes (tree group "Network"):** place and weather: A54, B41. Site type, grid connection and grid code: F04, F05, E01, A76, F08, G16. Boundary: A53. Units, lines, transformers and busbars with their properties (card of task 20): A18, A19, A21 to A25, A27, B28, B29, B32, and A26 (capacity of one unit, its only place). Existing units and years: C56, N06, N15, N21. Limits per year and joint optimisation of the electrical assets: C54, F18. Data-centre architecture, backup and cooling: C09, C11, C33, C35. Reserve obligation of storages: E25. Cost table with "apply a cost reference", equipment library: E63, A72, F11, H74. Imports from a list, a datasheet or a picture of a diagram (with task 49): A69, A70, H59.

**States:** empty project (the tree's groups with "add the first busbar"); nothing selected; many units (table capped with notice); properties closed; table closed; small window (tree folds, one main view); Guided cannot show this network (said when switching, nothing changed); calculating (toolbar shows progress, Stop); view only; lock held.

**Tests** (V18, F7, F8): a network is built, changed and calculated without Guided (browser test with real mouse: busbars, transformer, line, load, battery, connect, table edit, Calculate); selecting in tree, view or table selects in all three; the table shows the same value as the card and the engine's input for every column; a paste with one bad cell changes nothing; an edit that the server refuses rolls back and says why; read-only cells say why; switching to Guided keeps the selected unit and changes no value; every Expert node shows the same fields as its Guided step (one test over `texts/fields.ts`); the properties never stand beside an open card; 13 px text and 28 to 36 px rows from tokens only.

**Pictures:** the workbench for three templates, light and dark; table open and closed; properties open; five busbars; 1024 × 700; each state.

**Slices:** (1) `Workbench` areas, toolbar, `Tree`, status bar, about 1,400; (2) `UnitTable` with editing and paste; deletes `BottomPanel.tsx`, about 1,500; (3) `Messages`, free modelling with paste and duplicate, about 1,100; (4) `PlantText`; deletes `CampusFileForm.tsx`, about 1,300.

**Waits for:** task 14, task 20 (card as properties), task 18 (diagram). Slice 1 can start when tasks 14 and 18 slice 2 are on master.

**Depends on the owner's approval of the redrawn pages:** the arrangement of the areas, the control row, the tree's look and its five groups' contents. Fields, selection everywhere and the table's rules do not.

**Checked against the redrawn pages (`prototype-v2` and `pictures-v2`, 31 December; not approved yet; the page wins over this order where they differ in look or words):** ExpertEmpty, ExpertModel, Expert3D. Tool row: the four views, year slider, Add, Undo, Delete, Show, Table, Properties, and the red "Calculate" at the right. Tree: Network, Inputs, Limits, Studies, Results with counts. Table columns: Name, Type, Connected to, Size, Unit, Failures a year (failure rate), Repair time, h (MTTR), Investment (CAPEX), Highest loading. Status bar: "7 units, 5 busbars, 6 stages", "17 assumed values", the run state, the data state. Empty: "Nothing here yet", "Add", "Choose an example".
