# Expert: studies and Calculate

## Order (page lead, 31 December 2026; read on master afd1f0c6; shared rules in `../page-orders.md`)

All 41 functions of this task are also in task 52 (check and calculate). This task builds the Expert side: studies chosen and set up one by one, each started and read alone, beside the one Calculate for the chain.

**Files today:** `pages/results/AdequacyTab.tsx` (launches the reliability studies), `EhReferenceDesignPanel.tsx` (2,671), `McPanel.tsx` (1,028), `LoopPanel.tsx` (689), `MarginLoopPanel.tsx` (545), `FrontierPanel.tsx`, `LoopDrawing.tsx`, `LoopNotStarted.tsx`, `pages/GridspinePanel.tsx` (1,238), `pages/CampusElectricalPanel.tsx` run part, `CampusIslandSection.tsx`, `CampusDipsRestartSection.tsx`, `CampusHarmonicScanSection.tsx`, `IntentComparisonSection.tsx` (516), `DcArchitectureSection.tsx` compare, `components/studyChain/`, `components/gridReadiness/AfterRunChecks`, the solver block of `SolverSettings.tsx`, `pages/SolveQueuePanel.tsx` (gone with task 43), `pages/results/investment/BusinessCaseRun.tsx`, `InvestmentCaseRunPanel.tsx`.

**New in `pages/expert/studies/`**

| Part | Props and data | Functions | Replaces, deleted in the same slice |
|---|---|---|---|
| `StudyList` (tree group "Studies") | every study with its state from the result record (task 12) and the study chain: not run, running, done, done with goal missed or not decided, does not apply (with reason), out of date (what changed), failed; switched on or off for the chain | C28, D01, F56, N16 | `components/studyChain/StudyChainWorkspace.tsx`, `StageOpeners.tsx` |
| `StudySetup`, one per study | method and settings with source, from `texts/fields.ts`: sizing (solver, limits, whole year or windows, losses, unit commitment, network reduction); reliability as first sized, outage draws, resizing by energy cap or by reserve margin; outages with load flow; AC load flow; grid study (load flow, transformers, outages, short circuit); island study; load smoothing; architectures and design intents compared; investment case; chain feedback | B15, C45, D17 to D19, D21, D26, D29, D44, D55 to D57, D61, E49, F17, F35, F36, F38, F41 | the launch forms of `AdequacyTab.tsx`, `EhReferenceDesignPanel.tsx`, `McPanel.tsx`, `LoopPanel.tsx`, `MarginLoopPanel.tsx`, `GridspinePanel.tsx`, the run parts of the `Campus*` sections, `IntentComparisonSection.tsx`, `BusinessCaseRun.tsx` |
| `Run` (the frame's Calculate, plus "Run this study") | the same control as task 52: start, progress with time left and draws done, log, stop; a study that cannot start says why (N17 is shown on the result, task 55) | D02, D03, D05 to D07, H52, N18 | - (task 52's part, placed in the toolbar) |
| `Findings` | the same part as task 52, in the messages area of the workbench | A33, A79, C41, C63, D11 to D13, D15, F57 | - |
| uploads of outside results | EMT results judged; with task 59: PowerFactory results compared | F48 | the upload forms of the `Campus*` sections |
| warning | battery cells fail sooner than the sizing assumed | E42 | - |

Switching a study off never leaves a verdict that needs it: the result says "not checked" for it.

**States:** as in task 52; in addition, a study alone is out of date while the rest is current; a study needs another that has not run (named, with a button to run both); a study does not apply to this site; an uploaded result file refused with the reason.

**Tests** (R3 launch side, G4): every study of today can be started alone and in the chain, and its request equals today's for the same settings (compared per study on three templates); a study switched off leaves no pass that needs it; "does not apply" never counts as passed; settings save and revert; only changed settings are sent, a bad one never reaches the stored draft; Stop works in every study, also during the draws; Guided's Calculate and Expert's chain send the same request; a refused start shows the server's sentence; a study started by another user is shown as running, not startable.

**Pictures:** the study list in every state; setup of four studies; running with progress; both themes; 1024 × 700.

**Slices:** (1) `StudyList` with states and on-off; deletes the study chain workspace, about 1,200; (2) setup of sizing and the solver settings, about 1,200; (3) setup and start of the reliability studies; deletes their launch forms, about 1,500; (4) grid, island, smoothing, architecture and intent studies, about 1,500 (GridSpine reads); (5) investment case run, uploads, about 1,000 (Security: upload).

**Waits for:** task 60, task 52 (the Calculate control and findings); task 81 for the one chain. Slices 1 and 2 can follow task 52's slice 3.

**Depends on the owner's approval of the redrawn pages:** the look of the study list and of a study's setup. The list of studies, their states and the rule on switched-off studies do not.

**Checked against the redrawn pages (`prototype-v2` and `pictures-v2`, 31 December; not approved yet; the page wins over this order where they differ in look or words):** ExpertStudies. Tree under Studies: Calculations, Assumed values, How it calculates. Table Run, Calculation, Method, State with a tick per run.
