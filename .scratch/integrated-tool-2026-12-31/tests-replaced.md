# Today's front-end tests that the new pages replace, and what they prove

Page lead, 31 December 2026, master afd1f0c6. 1,066 test files under `pypsa-gui/frontend` were read by their titles (not run): 250 frame and views, 270 results, 546 inputs, start pages and assistant. The full lists, file by file, are in `tests-today/`. About 400 files test pure logic, the API client, stores and hooks; they stay as they are and are not listed here.

**Rule:** a PR that deletes a test of this list names the new test that proves the same guarantee (`page-orders.md`, rule 1). The ids are cited in the orders.

## Frame (task 14; states: task 15)

| Id | Today (files under `src/`) | Proves |
|---|---|---|
| F1 | `App.landmarks`, `App.panelChrome`, `App.dock`, `layout/dockAutoCollapse*` | one main landmark and one h1, skip link first; the assistant stays mounted on every page; Escape in its field closes nothing; it folds without losing focus |
| F2 | `layout/AppHeader.save*`, `Sidebar.unsavedResults`, `components` dialogs for overwrite | a refused save leaves "unsaved" and says why at every click; stored results are removed only after a yes, or saved under a new name |
| F3 | `layout/Sidebar.autosave` | no autosave during a calculation or on a project mismatch; a refusal stays visible until a save works |
| F4 | `layout/AppHeader.undoToast`, `components` status bar | undo names the step, says when there is nothing to undo, refreshes what depends on it; a failed poll never reads "up to date" |
| F5 | `layout/AppHeader.readOnlyReason`, `store/uiStore.readOnlyReason`, the six read-only and lock tests under `components`, `utils`, `api` | every change is blocked while read-only; the reason is the true one (other user by name, calculation running, view-only member); a viewer's status survives a later lock |
| F6 | `App.recovery`, `hooks/useProjectMismatchDetection` | tab and server disagree: banner after two reads, writes blocked, Reload or Switch; nothing reloaded silently |
| F7 | `layout/AppHeader.uiMode`, `store/uiStore.uiMode*`, `firstRunOrder`, `layout/flowSections*` | first-time users get Guided; an explicit choice is never overridden; the switch keeps the place and changes no value |
| F8 | `layout/Sidebar.taskOrder`, `Sidebar.uiMode`, `Sidebar.studies`, `layout/sidebar/*`, `Sidebar.issuesBadge` | steps in the fixed order, the same list folded and unfolded; no tick for a step that could not be read; a failed check never shows a clean mark |
| F9 | `layout/flowNavigation*`, `flowReturn*` | a "fix this" link opens the right field in both modes; Back restores page, scroll, mode, and in 3D the selected unit |
| F10 | the eight command palette tests under `components` | restore asks before overwriting; a parameter opens its field; absent ones are off with a reason; list semantics and Escape |
| F11 | `layout/Sidebar.reloadConfirm`, `openReload`, `newProject`, `unsavedNetwork`, `ProjectTabs*`, the project switching tests under `components` | opening, reloading or creating never drops unsaved work without a yes; refusals in the server's words; a slow open shows the project's name with Retry |
| F12 | `layout/AppHeader.runButton`, `runGate`, `runRequest`, `solveFeedback`, `studyStatus`, `studyDone`, `components/runStatus/*` | (moves with `RunControls`, replaced by tasks 52 and 63) Run is off with a reason that opens the field; a double click starts one run; Abort is reachable; a finished run never jumps to the result by itself |

## Views and card (tasks 18 to 20)

| Id | Today | Proves |
|---|---|---|
| V1 | `hooks/useAssetDrag`, `layout/Sidebar.drag`, `layout/CreationForm.prefill`, `mapDrop`, `site` | a drop lands on busbar, diagram, map or 3D with its place; view-only refuses it with the reason; a failed create leaves no placement |
| V2 | `layout/CreationForm.bounds`, `schema`, `units`, `tonneCosts`, `nextTimeSeries` | hidden limits are never sent; percent and per-kW are stored as fractions and per MW; blank cost stays blank; a new load opens its series |
| V3 | `canvas/CanvasStates`, `pluginContract`, `glyphs`, the canvas overlay and legend tests under `components` | a kind that exists only in the catalogue draws in every view without code; planned, built, out of service and assumed look different, with a legend in words |
| V4 | the six canvas and map tests and seven layout tests under `pages` (`TopologyCanvas*`, `MapCanvas*`, `topologyLayoutStore*`) | names are escaped; route points insert, move, remove and reset; coordinates stored as longitude, latitude; the layout is saved once, not lost on leaving; flow marks stop under reduced motion |
| V5 | `pages/Results*` pill and canvas result tests, `components/CanvasResultsContext*` | results on the picture vanish when another calculation replaces them; sizes count only what is built by that year |
| V6 | `site3d/site3dUiContract`, `bundleBoundary`, `noCdn`, `timeline.pin` | the view's fixed name and links (to be rewritten for "3D" and "Site plan"); three.js loads only with the 3D views; no outside address; 3D never moves the result's time |
| V7 | `site3d/AssociationPanel`, `PlacedEquipment` | preview, then Apply; overlap and roof refusals in words; a stale scene offers Reload; detach has undo |
| V8 | `site3d/SiteScenePanel`, `SiteCompanion`, `SiteCreationPanel`, `SiteAnchorField`, `SiteSetupSection`, `SiteEntryAction`, `LayoutImport`, `partialMapping`, `siteResume` | no place or no site: one reason and one link; proposals and imports apply only through a preview; writes check the revision they read; an unknown outcome is checked, never assumed |
| V9 | `site3d/SceneResultsPanel`, `sceneExport`, `SceneErrorBoundary`, `motion` | results only when switched on; a stale run reads "unavailable", never 0; export only on the server's yes; a crash shows a fallback; reduced motion stops the fly-in |
| V10 | the seven 3D panel tests under `components` (`Site*`) | view-only disables create, arrange and reset with a reason; a failed write leaves the site as it was; a finding selects its object |
| V11 | `site3d/useSiteDraw`, `dropRegistry`, `boundary`, `groupEdit` (logic, kept) and their use in the new `Boundary` and `MoveUnit` | fewer than three points is no boundary; Escape clears; group moves keep roofs |
| V12 | `site3d/filledSite`, `components/SiteEmptyNotice*` | a new site starts filled; an empty one says so and offers to add the equipment (N15) |
| V13 | `layout/PropertiesPanel.save`, `includesOutages`, `optionRoundTrip`, `energyHub` | fields the card does not list survive a save; a blanked limit is sent empty; an unticked switch clears; an unknown stored choice is kept and marked |
| V14 | `layout/PropertiesPanel.costBasis`, `tonneUnits`, `units`, `hooks/useAssetSchema.costs` | Save is off until the fields are read; a value is scaled by the basis it shows; no cost is written while units are unknown |
| V15 | `layout/PropertiesPanel.batteryParts`, `generatorSchema`, `s1c*`, `m5*`, `inflow`, `controls`, `properties/AssetFields.*` (seven "only where it applies") | per-km values follow the length; a series-driven field is read-only; rows for one kind show only there and never hide a set value; assumed stays marked until typed over |
| V16 | `layout/properties/AssetFields.catalogue`, `modeParity`, `fixLink`, `provenance`, `references`, `PropertiesPanel.provenanceS1c`, `helpTips` | names, units and ranges come from the catalogue; Guided and Expert show the same fields; a fix link focuses its field; the source mark stands on the right row |
| V17 | `layout/properties/ControlsBlock`, `RecipeCard`, `UnitSizeBlock`, `LifetimeInherit`, `FieldsPending` | save against the revision read, a conflict offers Reload and asks before dropping edits; a refused value keeps the entry and writes nothing; a blank lifetime names the default (N21) |
| V18 | `layout/BottomPanel`, `pages/results/asset/*` | table: range select, paste refused as a whole on one bad cell, edit rolled back on failure, 1,000-row notice (task 60 takes the table); one unit's results: a tiny value is a bound, never 0.00; missing samples stay blank |

## Start, project pages, settings, sign-in (tasks 42 to 44)

| Id | Today | Proves |
|---|---|---|
| S1 | `pages/ProjectsHomePage*`, `pages/projectsHome/*`, `layout/NewProjectWizard*`, `hooks/useCreateFromTemplate` | projects before the ways to start; "Files missing" cannot be opened; delete asks first; each way to start (blank, template, file, copy, study) creates and opens; a taken name is warned before any request |
| S2 | `pages/ScenariosPanel*`, `pages/CompareView*`, `pages/scenarioBundle/*` | branching saves the base first; an out-of-date side gives no difference; an unavailable value is a mark, never 0; a failed future is shown, never ranked |
| S3 | `pages/SnapshotsPanel*`, `OverviewPanel*`, `WorkspacePanel*`, `ImportExport*`, `components/workbook/*` | restore says what is removed; an import over unsaved work asks first; a workbook shows counts, assumptions and unmapped rows before anything is written |
| S4 | `pages/SolveQueuePanel*`, `hooks/useSolveQueue*`, `useRunNotifications` | only the owner's runs notify; a viewer cannot run again; "interrupted" is not "stopped by you" |
| S5 | `auth/*`, `pages/auth/*`, `pages/admin/*`, `../vite.auth-gate`, account page | signed-out users get only the sign-in pages; a busy server does not sign anyone out; keys are never shown; admin pages only for admins |

## Guided steps and Expert inputs (tasks 45 to 52, 60 to 63)

| Id | Today | Proves |
|---|---|---|
| G1 | `pages/hubDesign/HubDesignPanel*`, `StepRail*`, `SectionView*`, `flow*` | a step is ticked or blocked from the study's state with a reason; an unreadable state shows "?", never a tick or "Ready"; one error with Retry |
| G2 | `pages/hubDesign/cards/*` for start, site and data centre (16 files) | only values the user set are sent, the rest read "Assumed"; a bad value is refused on its own field; refusals use the field's label, never an engine key; replacing an edited series asks first |
| G3 | `pages/hubDesign/AssumptionsCard*`, `components/reliabilityGoal/*`, `IntegratedGoal*` | assumed values are listed and accepted in one step; editing one does not accept it; the one stored goal reads the same in both modes; unsaved typing survives leaving the page |
| G4 | `pages/hubDesign/IntegratedRun*`, `RunGridChecks*`, `components/flowScope/*`, `pages/IssuesPanel*` | Calculate sends the same request in both modes; it is blocked in words when an input is missing; a failed check reads "could not check", never "no issues"; each finding links to its field |
| G5 | `pages/TimeSeriesManager*`, `components/series/*`, `LoadProfileManager*`, `ProfileStudio*` (task 47) | an upload shows old and new and unknown columns; apply uses exactly the previewed settings; a measured series is never generated over; a refused file says why |
| G6 | `pages/ModelHorizon*`, `modelHorizon/*`, `components/timeBase/*` | the step reads from the project, not a form default; a switched-off sampling step says why |
| G7 | `pages/SolverSettings*`, `pages/solver/*`, `components/studyBasis/*` | Save sends only changed fields; a bad value never reaches the draft; a limit shows its source (assumed, yours, grid code, template); a change of a criterion needs a reason |
| G8 | `pages/Campus*` (inputs), `components/gridReadiness/` input rows, `pages/GridspinePanel*` | unconfirmed grid-code limits block the run unless allowed; an extracted limit shows clause, page and quote; only edited fields are sent |

## Results, reports, files (tasks 53 to 59, 64)

| Id | Today | Proves |
|---|---|---|
| R1 | `pages/results/SummaryTab`, `HeadlineStrip`, `pages/hubDesign/cards/Results*`, `headline*`, `verdictWords` | goal reached, not reached, not decided or not set, in the same words everywhere (N24); "out of date" once, figures dimmed, no pass mark; a missing figure gives its reason, never 0 |
| R2 | `pages/results/IntegratedDesign*`, `SizedDesignTable*`, `front/*` | the page prints only what the server says; every built unit equals the report on every template; taking a design shows the whole list first |
| R3 | `pages/results/AdequacyTab`, `EhReferenceDesignPanel*`, `LoopPanel*`, `MarginLoopPanel`, `McPanel`, `LoopDrawing`, `FrontierPanel` | "not decided" is never "met"; ranges, never plus-minus; assumed failure data is said beside the verdict; draws show progress and can be aborted (N11, N17, N18) |
| R4 | `pages/results/AssumedDataLines`, `BatteryNote`, `LeftOutLine`, `SiteAssumedNote`, `RamSummary`, `ReserveMarginPanel` | what was left out or assumed is named first (N19); a met reserve margin is not a met reliability goal |
| R5 | `pages/results/Fmea*`, `FmecaSection`, `RbdSection`, `CommonCauseSection`, `MaintenanceSection`, `StressScenarioEditor` | an unpriced risk reads "Not set", never 0; study rows are out of date after an edit; a version conflict asks for a reload |
| R6 | `pages/results/` build and operation tabs (15), load and flow tabs (11), unit-trip and firm-power cards (6) | "not available", "not modelled" and "does not apply" are told apart and never read 0; an unsolved hour is named and nothing is compared with it |
| R7 | `components/gridReadiness/*` checks, `pages/Campus*` result sections, `pages/results/GridStudyTabs`, `ControlStudyTabs`, `GridRiskTab` | a check not judged never reads pass; demo or indicative inputs never give a bare pass; an estimate is called an estimate |
| R8 | `pages/results/investment/*` (46), `BillTab*`, `ContractsRevenueTab`, `InvestmentTab*`, `pages/economics/*`, `pages/commercial/*` | a missing figure is "not established" with its reason; one out-of-date mark names what changed; the figure without end value stands beside the one with it (N10); an unpriced line is left out of the total, with why |
| R9 | `pages/reports/*`, `pages/decision/*`, `pages/hubDesign/DownloadReport*` | unverified numbers are marked; a report from an older run asks for a new run; a refused download says why |
| R10 | `pages/results/ExportsTab*`, `SpecialistPacketTab`, `EquipmentScheduleTab`, `components/studyChain/*` | an out-of-date export says so in the file and offers the stored run; "Done" says beside it when the goal was missed (N16) |
| R11 | `pages/results/NotSolved`, `RunBoundView`, `emptyStates`, `unavailableBlock`, `pastRunParity`, `resultsOutOfDate`, `sectionWords` | before a calculation a page says what is missing; an edited study is "out of date", never "not run"; an older run is named, never "latest" (N20) |

## Assistant (tasks 23, 24)

| Id | Today | Proves |
|---|---|---|
| A1 | approval card tests (18) | a malformed or incomplete card cannot be approved; Apply sends exactly the ticked rows; an uncertain write never reads as done |
| A2 | honest outcome tests (14), checked answers | a job not done gets no tick; checked text needs its receipt; unavailable is never 0 |
| A3 | navigation tests (19), `utils/uiContext*` | a late action never overrides the user's newer move; "Opened" only for what is really on screen; the page context sends names only, no figures |
| A4 | streaming, transcript and turn tests (18), queued sends (7) | retry and edit rewind the server's history first; a prepared request is never sent by itself; Stop clears the queue |
| A5 | voice tests (8), files (4), settings and memory (7), dock (12) | the microphone stops on every exit; nothing dictated is sent by itself; keys never shown; no key: the place says so and the rest works; a memory names no project the user cannot open |
| A6 | `components/chatLinkSeam`, card text tests (3) | text from a card is never markup; links only to the app's own pages and uploads |

## Guards that must be widened or rewritten, not lost

| Guard | Today it looks at | Needed |
|---|---|---|
| `colourLiteral.guard`, `statusFill.guard`, `textColour.guard`, `theme.contrast`, `typeTokens`, `brand.theme` | all of `src/`, `index.css` | new tokens added to the contrast pairs; `typeTokens` rewritten for the new sizes (task 13); allow list shortened as old pages go |
| `uiCopyGuard`, `plainNames` | all of `src/`, names `CompareView`, `SiteOverlay` and others by path | paths updated in the PR that replaces each named page |
| `catalogueLabels.guard` | only `pages/hubDesign/`, `layout/properties/` | roots widened to `views/` and new page folders (task 16) |
| `pages/results/chartStandard`, `timeAxis` | only files in `pages/results/`, seven tabs by name | moved onto `ui/ChartFrame` so every chart is covered (task 13, slice 4) |
| `exportsSayOutOfDate.guard` | every place that saves a file, by path | each moved download re-listed with its reason (tasks 58, 59) |
| `pages/decision/vocabularySource` | its own folder | follows the decision pages |
| `site3d/site3dUiContract`, `timeline.pin`, `bundleBoundary` | `MapModeSwitcher.tsx`, `SiteCanvas.tsx` by path | rewritten in tasks 18 and 19 for the new files and names |
| Word parity with the server (about 25 tests, listed in `tests-today/`) | sit inside tests of pages that go | moved to `texts/` before their page's test is deleted |
| Snapshots `AppHeader.expertUnchanged`, `Sidebar.expertUnchanged`, `Results.expertUnchanged`, `FmeaTab.expertUnchanged`, `ChatPanel.sendRequest` | today's markup | deleted with their page; they prove "unchanged", which no longer holds |

## Not proven today (new tests needed, no old one to carry over)

The Blank, Satellite and Hybrid canvases have no test of "the same in both views"; no test drags with a real mouse; no test covers a phone; no test compares the engines' inputs with the fields on screen.
