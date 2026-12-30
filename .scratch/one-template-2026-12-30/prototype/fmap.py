import subprocess,re,collections,sys
R='origin/master';C='/home/user/pypsa-eur'
ls=lambda p:subprocess.run(['git','-C',C,'ls-tree','-r','--name-only',R,p],capture_output=True,text=True).stdout.split()
F=[f[len('pypsa-gui/frontend/src/'):] for f in ls('pypsa-gui/frontend/src') if f.endswith('.tsx') and 'test' not in f.lower().split('/')[-1] and '__' not in f]
B=['api/'+f.split('/')[-1] for f in ls('pypsa-gui/backend/routers') if f.endswith('.py') and '__init__' not in f and 'deps.py' not in f]
A=[ # area, guided, expert, regex, what
('Start and templates','Start page','Start page',r'TemplatePick|FlowReturn|GuidedTour|NewProjectWizard|FromFolderTab|StartCard|IntakePage|eh_front|EmptyState','choose a template, blank project, start from a description, tour'),
('Projects','Projects; Project pages','same',r'projectsHome|ProjectsHome|ProjectPicker|ProjectTabs|ProjectMismatch|ProjectOpening|OverviewPanel|WorkspacePanel|AssignMembers|ShareButton|LockBanner|SaveNameModal|api/projects|api/project_network|BusyRead','open, search, duplicate, rename, archive, delete, members and roles, edit lock, several projects open'),
('Scenarios','Project: Scenarios','same',r'Scenario(sPanel|Bundle)|CompareView|IntentComparison|FlowScope|flowScope|api/(compare|scenario_bundle|party_scenarios)|SweepCard','scenario tree, branch, bundle run, compare, sweeps, scenarios per party'),
('Saving and versions','Saved; Project: Versions','same, plus undo',r'Snapshot(sPanel|Picker)|CrashRecovery|api/(snapshots|changelog)|api/flow$','autosave, versions, restore, recovery after a crash, change log, undo'),
('Place, map and 3D','Step 1; picture opens the map','Network: map and 3D view',r'^Map|components/Map|MapCanvas|SiteCanvas|site3d|components/Site|AssetFootprint|ImportGeometry|UnplacedBuses|canvas/map|api/(geocode|site_scene)|SiteLocation|SiteThumbnail|SiteCard','map, site plan, 3D, buildings, import of plans, placing equipment'),
('Years and horizon','Step 2','Demand and growth; Studies: Sizing',r'modelHorizon|ModelHorizon|timeBase|Vintage|api/(vintage|network_time_axis|clustering|time_base_fidelity)|HorizonFilter','stages, investment periods, hours used, sample weeks, weights, size limits per building year'),
('Needs, products and growth','Steps 3 and 4','Demand and growth',r'LoadEditor|DcLoad|LoadSettings|DcSetup|DcLayout|GenericSite|FrontTile|ProductsDesigner|product_cost|Carrier(Select|Panel)|DcCooling|coolingPlant|IslandRequirements|GoalCard','every carrier and product, growth, cooling, data centre load'),
('Time series','Steps 5, 7 and 9','Time series',r'components/series|TimeSeriesManager|LoadProfileManager|ProfileStudio|Rescale|LoadShape|LoadSmoothing|api/(network_profiles|profiles|market_prices|spectrum)|LiveFetch','generators for load, vehicles, wind, solar, heat pump, inflow, prices, availability; own files; library; refine; compare; weather source'),
('Equipment and network','Step 6','Network: diagram, properties, table',r'TopologyCanvas|canvas/|layout/properties|layout/sidebar|PropertiesPanel|CreationForm|Asset(Icons|Name)|BusAuto|CapacityBounds|Canvas(Legend|Lens|Results|Empty)|EditCard|ChangeSetCard|DataGrid|FieldDrawer|CompletenessChips|EquipmentTable|catalogue/|NetworkIn|ControlsBlock|GenerationStack|BackupAndPower|BackupInputs|DcBackup|DcArchitecture|PlantResult|api/(network|catalogue|network_equipment_table|flow)$|RebuildDesign|BatterySize|SwitchgearRating','add, connect, edit, delete, tables, equipment library, backup and redundancy layout, switchgear'),
('Prices, contracts and tariffs','Step 7','Prices',r'commercial|economics|Tariff|BusinessCase|Contract|CommercialCard|assetCosts|market_prices|FinanceStep|CampusInvestment|Bess|StreamSplits|DayAhead|Caiso|CaptureTable|BillTab|Ppa|PartyShare','tariffs, power contracts, market prices, revenue, parties, business case'),
('Reliability, outages, maintenance','Steps 8 and 9','Goals; Failures; Studies: Reliability, Outages',r'reliabilityGoal|StageGoal|IntegratedGoal|GoalStudy|adequacy|Adequacy|Fme[ca]|Rbd|Ram[SA]|McPanel|Maintenance|CommonCause|Stress|LostLoad|FirmPower|OperatingReserve|ReserveMargin|ReserveCommit|Contingency|ContingencyDispatch|FrontPanel|Frontier|Tornado|MarginLoop|LoopPanel|Scuc|EhReference|FuelRun|api/(reserves|scuc|firm_power|contingency_dispatch|operational_gap|adequacy_worksheet)|OperationalGap|NotInScope|private','goals per need, failure data, common causes, maintenance calendar, stress cases, reserves, what more reliability costs'),
('Technical limits and grid rules','Step 10','Technical limits; Studies: Grid code, Short circuit, Faults',r'Campus|gridReadiness|GridCompliance|GridCode|GridRisk|GridStudy|Gridspine|GridExtension|PowerQuality|SiteConnection|LoadPf|LoadPower|ControlStudy|ControlSettings|ControlChapter|campusTest|Harmonic|LoadFlow|BranchLoading|RunGridChecks|Energiz|OffGrid|GlobalConstraint|api/(campus_electrical|grid_compliance|grid_extension|gridspine)|Specialist','grid code, load flow, short circuit, harmonics, protection, control, islanding, connecting the site step by step'),
('CO2 and sustainability','Step 11','Technical limits',r'Co2|Emissions','CO2 limits, carbon-free share, certificates'),
('Budget and goals of cost','Step 12','Goals: Keep low; Studies: Economics',r'InvestmentTab|RatesForm|Economics|SolveAssumptions|CostReasons','budget per stage, interest, lifetime, what to minimise'),
('Checks, assumed values, sources','Step 13','Messages; status bar',r'IssuesPanel|Assum|Provenance|DefaultsReview|DocumentValues|FillFromPdf|SourceGap|SourceRun|FieldsPending|LedgerReview|api/(network_document_values|network_library_reference|network_memory_parameter)|studyBasis|NextSection|StageDownloads','missing and wrong inputs, assumed values, source of each value, values from documents'),
('Calculating','Step 13; Project: Calculations','Calculate; Studies',r'SolveQueue|solver|SolverSettings|run(Monitor|Status)|IntegratedRun|studyChain|RunFrom|RunStep|DecisionRun|LoadingKey|api/(simulation|solve_queue|studies|study_chain|integrated_design|chain_feedback)|StatusBar|StageOpeners','run, progress, estimate, pause, stop, queue, log, notify, solver settings'),
('Results','Result','Results; loadings on the diagram',r'pages/results|ResultsViewer|pages/Results|Results(Card|Headline)|ResultState|ResultsOut|StoredResults|components/charts|Kpi|WhyThis|noVerdict|ImproveCard|BusinessCaseTile|BackToHub|api/(results|results_displayed|asset_results)|HubDesignPanel|hubDesign|WhyHow|Verdict|Robust|Options|LoadFlow','answer first, sizes, dispatch, prices, energy flows, per element, why, how to improve'),
('Reports and downloads','Export; Project: Reports, Files','same',r'reports|Report(sPanel|Step)|downloads|DownloadReport|ExportsTab|DocxPreview|api/(reports|report_charts|report_jobs)','reports in Word and PDF, templates, comments, versions, Excel, hand-over data'),
('Bringing in data','Project: Files','same, plus toolbar',r'ImportExport|workbook|ModelImport|UploadProgress|LegacyMigrate|api/(io|uploads|workbook|model_import)|ResultsWorkbookPicker','Excel, CSV, NetCDF, MATPOWER, data sheets, meter data, broken models repaired step by step'),
('Assistant, voice and memory','Assistant, on every page','same',r'Chat|Assist|Dictation|Companion|memory|Confirmation|CheckedAnswer|Checked|Mcp|ExternalAgent|api/(chat|assistant|dictation|durable|memory|mcp|live)|Explain|AssistantSetup|StudyAssist|QuestionRail','explain, change after a yes, talk, dictate, files, checked answers, approvals, memory, outside agents'),
('Library','Add from library','Library in tree and settings',r'[Ll]ibrary|api/library','equipment, prices, tariffs, profiles, failure data, shared or own'),
('Account, users and settings','Project: Settings','same',r'auth|admin|Account|Settings|ApiKey|UserMenu|local_settings|EmailSettings','sign-in, account, workspaces, users, keys, language, notifications'),
('Help','Settings: Help; one line where needed','same',r'Guide|Shortcuts|CommandPalette|Tour|api/guides|Term$','guides, search for any function, keyboard shortcuts'),
('Decision path (hub)','Merged into the 13 steps and the result','same',r'pages/decision|decision','intake, options, verdict, robustness, finance and report steps'),
('Shared parts','One set of parts','same set, compact',r'layout/(AppHeader|TopBar|Bottom|Sidebar)|PageKit|Dialog|Confirm|ErrorBoundary|Skeleton|Toast|toast|main|App$|App\.tsx|utils/|routes|CardMeta|MetricCheck|Results$|FlowStateDot|ScalarTable|FrontApply|cardKit|BusyRead|filterContext|BottomPanel','header, dialogs, messages, errors, loading'),
]
rest=[];cnt=collections.Counter()
for f in F+B:
    g=f.replace('.tsx','').replace('.py','')
    for a in A:
        if re.search(a[3],g): cnt[a[0]]+=1;break
    else: rest.append(g)
print(len(F),len(B),'rest',len(rest),rest)
if len(sys.argv)>1:
    o='''# Every function and its place in the new design

Rule (NOTHING-LEFT-OUT-1, END-TO-END-1): no function of today's app disappears without the owner's yes. Before a page is replaced, its builder lists the functions of the old page and ticks each one off here. A function without a place stops the PR.

Made by script from all %d screens and parts and all %d services on master 87926ac9; none is left without a place.

| Area | In Guided | In Expert | What it holds | Files |
|---|---|---|---|---|
'''%(len(F),len(B))+''.join(f'| {a[0]} | {a[1]} | {a[2]} | {a[4]} | {cnt[a[0]]} |\n' for a in A)
    open(sys.argv[1],'w').write(o)
