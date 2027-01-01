# Front end request audit

Static source audit only. No browser measurements or production changes were made.

Base SHA: `bab0341b5ee4b11cf852d72d3122dcadedf04776`
Command: `node pypsa-gui/frontend/scripts/query-key-audit.mjs pypsa-gui/frontend/src`
Repeated run: byte-identical output.

## Counts

- Query entries: 753
- Query entries with a resolved API URL: 696 (92.4%)
- Unresolved records: 260 (see `not_resolved` in script JSON; includes query URL/key resolution and API binding cases)

| Finding | Groups | Places |
|---|---:|---:|
| Same URL pattern under multiple key roots | 10 | 260 |
| One key root with differing freshness or polling options | 34 | 476 |
| Fast or unbounded polling | 1 | 25 |
| Project URL without nk scoping | 1 | 62 |
| API request outside React Query in component/effect | 0 | 0 |

Findings are grouped by shared URL pattern or query key root. Place counts include every associated query location.

## Ten highest-volume cases by finding

Each row gives group volume and a source location from that group. For the single-group polling and project-key findings, the list shows the first ten places by path and line.

### Same URL pattern under multiple key roots

- 96 places — `catalogue/ConnectionsInput.tsx:29` — URL pattern /api/network/{} uses multiple query key roots
- 96 places — `catalogue/ConnectionsInput.tsx:29` — URL pattern /api/projects/{}/sites uses multiple query key roots
- 26 places — `layout/properties/cardKit.tsx:404` — URL pattern /api/simulation/solver_config uses multiple query key roots
- 21 places — `components/ChatLaunchGreeting.tsx:128` — URL pattern /api/simulation/status uses multiple query key roots
- 8 places — `components/series/LoadSeriesEditor.tsx:144` — URL pattern /api/projects/{}/eh_template uses multiple query key roots
- 4 places — `layout/properties/cardKit.tsx:797` — URL pattern /api/network/timeseries/{}/{} uses multiple query key roots
- 3 places — `components/gridReadiness/ConnectionLimits.tsx:206` — URL pattern /api/network/asset_schema/{}/units/{} uses multiple query key roots
- 2 places — `components/memory/MemoryDialog.tsx:98` — URL pattern /api/auth/org-members uses multiple query key roots
- 2 places — `pages/results/LoadFlow.tsx:117` — URL pattern /api/results/lines uses multiple query key roots
- 2 places — `pages/results/LoadFlow.tsx:134` — URL pattern /api/results/prices uses multiple query key roots

### One key root with differing freshness or polling options

- 110 places — `components/CanvasResultsContext.tsx:168` — key root results has differing staleTime or refetchInterval values
- 28 places — `components/CommandPalette.tsx:319` — key root buses has differing staleTime or refetchInterval values
- 24 places — `components/CanvasResultsContext.tsx:334` — key root generators has differing staleTime or refetchInterval values
- 24 places — `catalogue/ConnectionsInput.tsx:29` — key root links has differing staleTime or refetchInterval values
- 23 places — `App.tsx:309` — key root projects has differing staleTime or refetchInterval values
- 22 places — `components/CanvasResultsContext.tsx:356` — key root storage_units has differing staleTime or refetchInterval values
- 20 places — `components/CanvasResultsContext.tsx:338` — key root loads has differing staleTime or refetchInterval values
- 20 places — `components/ChatLaunchGreeting.tsx:128` — key root simulationStatus has differing staleTime or refetchInterval values
- 17 places — `components/VintagePeriodBoundsModal.tsx:49` — key root investmentPeriods has differing staleTime or refetchInterval values
- 16 places — `pages/commercial/CommercialShell.tsx:112` — key root commercial has differing staleTime or refetchInterval values

### Fast or unbounded polling

- `App.tsx:309` — projects; 30000 interval; (unspecified) enabled
- `components/ChatPanel.tsx:1684` — (unknown root); 30000 interval; (unspecified) enabled
- `components/CrashRecoveryBanner.tsx:25` — projects; 30000 interval; (unspecified) enabled
- `components/StatusBar.tsx:52` — undoInfo; 3000 interval; (unspecified) enabled
- `components/memory/DreamReview.tsx:21` — memory; q => (isDreamLive(q.state.data) ? POLL_MS : IDLE_POLL_MS) interval; (unspecified) enabled
- `frame/useSave.ts:66` — undoInfo; 3000 interval; (unspecified) enabled
- `hooks/useResultsStatus.ts:50` — simulationStatus; (q) => (q.state.data?.running ? 1500 : RESULTS_STATUS_IDLE_POLL_MS) interval; (unspecified) enabled
- `hooks/useSolveQueue.ts:37` — (unknown root); queueRefetchInterval interval; (unspecified) enabled
- `layout/AppHeader.tsx:236` — meta; 30000 interval; (unspecified) enabled
- `layout/AppHeader.tsx:326` — undoInfo; 3000 interval; (unspecified) enabled

### Project URL without nk scoping

- `components/CommandPalette.tsx:407` — snapshots-list; (unspecified) interval; !!currentProject enabled
- `components/series/DefaultsReview.tsx:42` — (unknown root); (unspecified) interval; (unspecified) enabled
- `components/series/LoadSeriesEditor.tsx:144` — eh-template; (unspecified) interval; (unspecified) enabled
- `components/series/LoadSeriesEditor.tsx:154` — site-anchor; (unspecified) interval; !!dcBlock?.ambient && DC_OWNED_LOADS.includes(component) enabled
- `components/series/RenewableTuner.tsx:26` — (unknown root); (unspecified) interval; (unspecified) enabled
- `components/series/WeatherBar.tsx:35` — (unknown root); (unspecified) interval; (unspecified) enabled
- `components/studyBasis/StudyBasis.tsx:22` — (unknown root); (unspecified) interval; enabled && !!project enabled
- `components/studyChain/stageChain.tsx:269` — (unknown root); q => (q.state.data?.stages.some(r => r.status === 'running' || r.applies === 'unread') ? RUNNING_REFETCH_MS : false) interval; !!project enabled
- `components/studyChain/stageChain.tsx:277` — (unknown root); (unspecified) interval; !!project enabled
- `hooks/useIntegratedDesign.ts:16` — (unknown root); (unspecified) interval; project != null enabled

### API request outside React Query in component/effect

No cases found.

## Probably meant; review before consolidating

These overlapping URL patterns stay in findings. The URL normalizer removes query strings and turns dynamic path segments into `{}`, so static equality can hide distinct resources or caller parameters. Check the request arguments and returned data before sharing a key:
- URL pattern /api/network/{} uses multiple query key roots; roots: `generators, links, storage_units, stores, transformers`; example `catalogue/ConnectionsInput.tsx:29`.
- URL pattern /api/projects/{}/sites uses multiple query key roots; roots: `generators, links, storage_units, stores, transformers`; example `catalogue/ConnectionsInput.tsx:29`.
- URL pattern /api/simulation/solver_config uses multiple query key roots; roots: `commercial, simulation, solverConfig`; example `layout/properties/cardKit.tsx:404`.
- URL pattern /api/simulation/status uses multiple query key roots; roots: `lastRunNote, simulationStatus`; example `components/ChatLaunchGreeting.tsx:128`.
- URL pattern /api/projects/{}/eh_template uses multiple query key roots; roots: `adequacy, eh-template`; example `components/series/LoadSeriesEditor.tsx:144`.
- URL pattern /api/network/timeseries/{}/{} uses multiple query key roots; roots: `timeseries, timeseries-multi`; example `layout/properties/cardKit.tsx:797`.
- URL pattern /api/network/asset_schema/{}/units/{} uses multiple query key roots; roots: `assetUnits, loads`; example `components/gridReadiness/ConnectionLimits.tsx:206`.
- URL pattern /api/auth/org-members uses multiple query key roots; roots: `org-members, org-members-for-assign`; example `components/memory/MemoryDialog.tsx:98`.
- URL pattern /api/results/lines uses multiple query key roots; roots: `results, results_lines`; example `pages/results/LoadFlow.tsx:117`.
- URL pattern /api/results/prices uses multiple query key roots; roots: `results, results_prices`; example `pages/results/LoadFlow.tsx:134`.

## Shared fixes to consider

- Multiple key roots for one URL: give the shared endpoint one query-key factory that includes every data-shaping parameter.
- Different options for one root: centralize freshness and refetch defaults for that root.
- Fast or unbounded polling: use a shared interval policy that stops when the resource is no longer active.
- Project URL without `nk`: scope the key through `nk(projectId, root, ...)` wherever the response belongs to a project.
- Requests outside React Query: move component and effect reads behind shared query hooks so cache ownership and lifecycle are consistent.

No fix is included in this audit.
