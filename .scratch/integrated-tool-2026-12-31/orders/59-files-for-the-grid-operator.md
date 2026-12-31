# Files for the grid operator

## Order (page lead, 31 December 2026; read on master afd1f0c6; shared rules in `../page-orders.md`)

**Files today:** `pages/results/SpecialistPacketTab.tsx`, `ExportsTab.tsx` (PSS/E, MATPOWER and stored-run parts), `GridStudyTabs.tsx` (deliverables part), `pages/CampusModelAssignment.tsx` (276), the PSS/E and PowerFactory export parts of `pages/CampusElectricalPanel.tsx` and `CampusIslandSection.tsx`, `CampusControlStrategySection.tsx` (settings sheet), `components/studyChain/` downloads (`StageOpeners.tsx`), `pages/GridspinePanel.tsx` (PowerFactory compare: task 56), the server's export routes (unchanged here).

**New in `pages/project/files/operator/` (Project: Files, a section "For the grid operator" on the `Files` page of task 43)**

| Part | Props and data | Functions | Replaces, deleted in the same slice |
|---|---|---|---|
| `StudyCases` | PSS/E study cases per critical hour of the island study; the PSS/E bundle for one critical hour; PowerFactory study cases; each row names the design it carries (the taken design of task 09) and the result it was made from | F46, F49, F66 | the export parts of the `Campus*` panels, `ExportsTab.tsx` PSS/E part |
| `DynamicModels` | which dynamic model each unit gets in the export, with its source | F47 | `CampusModelAssignment.tsx` |
| `SettingsSheet` | pick a design and download its control settings sheet | F50 | the sheet part of `CampusControlStrategySection.tsx` |
| `Deliverables` | the grid code's deliverables with their state; data needed per deliverable; "freeze the study data used for this deliverable" as a button on its row, with what is frozen and when (F53's place) | F51, F52, F53 | the deliverables part of `GridStudyTabs.tsx` |
| `OperatorComments` | comments of the grid operator, logged and answered, each tied to a deliverable | F54 | `SpecialistPacketTab.tsx` comments part |
| `CompliancePack` | build and download the compliance report pack; hand-over files of the study chain; upload of a data request | F55, C47 | `SpecialistPacketTab.tsx`, `StageOpeners.tsx` downloads |

**States (never hidden):** no grid study yet (what to calculate first); files made from a result that is now out of date (marked in the list and inside the file; the stored run is still offered); a unit without a dynamic model (named; the export says "assumed" for it); frozen data differs from today's inputs (said, with what changed); a deliverable waiting for data; export refused with the server's reason; export running; view only (download yes, freeze, answer and assign no).

**Tests** (R10): the exported case opens in the check reader and carries the taken design (sizes of the units equal the result record's); a case from an out-of-date result says so and offers the stored run; freezing stores what the deliverable used and a later input change does not alter the frozen data; an unassigned unit is named before the export, never silently defaulted; every download is listed in `exportsSayOutOfDate.guard`; a viewer cannot freeze, answer or assign; a refused upload changes nothing.

**Pictures:** the section with cases, deliverables with one frozen and one waiting, comments, the pack; out of date; both themes.

**Slices:** (1) `StudyCases`, `DynamicModels`; deletes `CampusModelAssignment.tsx`, about 1,300; (2) `Deliverables` with freeze, `OperatorComments`, about 1,300; (3) `CompliancePack`, `SettingsSheet`, hand-over files; deletes `SpecialistPacketTab.tsx`, about 1,100. Security and GridSpine read every slice (exports, uploads, stored files).

**Waits for:** task 56 (grid checks), task 43 slice 2 (`Files` page), task 09 (taken design), task 12.

**Depends on the owner's approval of the redrawn pages:** only where this section stands and the look of a deliverable's row. What is exported and the out-of-date rule do not.

**Checked against the redrawn pages (`prototype-v2` and `pictures-v2`, 31 December; not approved yet):** drawn only as Expert's Results node "Hand over"; no picture yet.
