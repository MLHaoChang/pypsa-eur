# Start page

## Order (page lead, 31 December 2026; read on master afd1f0c6; shared rules in `../page-orders.md`)

**Files today:** `pages/ProjectsHomePage.tsx` (834), `pages/projectsHome/ProjectCardMenu.tsx`, `layout/NewProjectWizard.tsx` (944), `layout/FromFolderTab.tsx`, `newProjectVocabulary.ts`, `hooks/useCreateFromTemplate.ts`, `useOpenProjectKind.ts`, `useProjectDeepLink.ts`, `components/workbook/` (`WorkbookImportDialog`, `ModelImportDialog`, `ModelSuggestions`), `pages/hubDesign/cards/StartCard.tsx`, `GenericSiteForm.tsx` (412) with `genericSite.ts`, `pages/decision/` (21 files: `DecisionHub`, `Intake`, `TariffStep`, `LedgerReview`, `RunStep`, `Verdict`, …), `components/BrandMark.tsx`.

**New in `pages/start/`**

| Part | Props and data | Functions | Replaces, deleted in the same slice |
|---|---|---|---|
| `StartPage` | projects first (picture, name, state from the Result shape: no result, current, out of date, goal reached or not; "View only"; "Files missing"), then one way to start | H01, H11 | `ProjectsHomePage.tsx` |
| `ProjectCard` with its menu | open, copy, rename, delete (asks first), download; no menu for a viewer | H08, H14 (shown here, owned by task 43) | `ProjectCardMenu.tsx` |
| `WaysToStart` | nine template cards with our pictures (`ui/ChoiceCard`), "Your own site", empty project, from a single line diagram, from a filled workbook, from a model or project file, "Do I need a battery?" | H02, H03, C02, C05, H04 | `NewProjectWizard.tsx`, `StartCard.tsx`, `GenericSiteForm.tsx` |
| `StartQuestions` | the few questions of a template (name, load today and at the end, first year, years, stages); they fill the same stored values as steps 1 to 5, nothing of their own (plan: C05, C17) | C05, C17, C18 | `genericSite.ts` request code, `pages/decision/Intake.tsx`, `TariffStep.tsx` |
| `FromFile` | workbook, model (PSS/E, PowerFactory, PLEXOS), project file, folder on this computer (desktop only), older desktop projects, unclaimed projects; preview with counts, assumptions and unmapped rows before anything is written; suggested repairs to accept | G63, A66, A67, A68, H05, H06, H07 | `components/workbook/*Dialog.tsx`, `FromFolderTab.tsx` |
| "Do I need a battery?" | a quick start into the same path and the same calculation (STEP-ORDER-1 point 5): its answers become inputs of steps 4, 7, 8 and 9, its assumptions the check page (task 52), its run the one Calculate, its verdict the result page (task 53) | H04, C19, C20 | `pages/decision/` entry, intake, run and ledger pages (verdict and report pages go with tasks 53 and 58) |

Every way to start ends on step 1 with its values filled and marked "Template" or "Yours".

**States:** no project yet; projects loading; list could not be read (said, with Retry; never "no projects"); files missing; view only; name taken (warned before any request); create refused (the server's sentence beside the field); import preview with unmapped rows; signed out; desktop and web differ only by the folder entry; phone (list and open, no create).

**Tests** (`../tests-replaced.md` S1, S3, S5): each way to start creates one project and lands on step 1 with the values asked; a project with missing files cannot be opened; delete asks first and closes the open project; a taken name is warned before any request; an import writes nothing before Apply and sends the preview it showed; a viewer's card has no menu; admin and folder entries only where allowed; the quick start gives the same figures as the same inputs typed in the steps. Browser test: three templates from the start page to step 1.

**Pictures:** start page with none, three and many projects; the template cards; each way to start; both themes; 1024 × 700; phone.

**Slices:** (1) `StartPage`, `ProjectCard`; deletes `ProjectsHomePage.tsx`, about 1,300; (2) `WaysToStart`, `StartQuestions` for templates and "Your own site"; deletes `NewProjectWizard.tsx`, about 1,500; (3) `FromFile`, about 1,400 (Security reads: imports); (4) "Do I need a battery?" on the common path, about 1,200, after tasks 46, 48 and 50 have their steps.

**Waits for:** task 14 (frame), task 13. Until tasks 45 to 52 are built, "step 1" is today's Guided page reached through `frame/steps.ts`.

**Depends on the owner's approval of the redrawn pages:** order and size of projects and template cards, the pictures, the wording of the start questions, where the file imports stand. The stored values the questions fill do not.

**Checked against the redrawn pages (`prototype-v2` and `pictures-v2`, 31 December; not approved yet; the page wins over this order where they differ in look or words):** Main, Home. Project list: heading "Your projects", red "New project", cards with kind, place, state chip and day. New project: "What do you want to plan?" with eight example cards (Data centre, Port, Industrial plant, Hydrogen and ammonia hub, Island microgrid, Mining concentrator, Wind and solar with battery, Truck charging depot) and "Or start another way": Empty project, From a single line diagram, From a description. This order's `WaysToStart` has nine cards and four more ways (own site, workbook, model or project file, "Do I need a battery?"); none of today's functions is dropped: the ones not drawn stay under "Or start another way" as small cards in one row (owner's rule NOTHING-LEFT-OUT-1, relayed by the coordinator on 31 December; the page is redrawn so).
