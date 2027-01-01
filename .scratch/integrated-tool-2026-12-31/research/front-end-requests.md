# Front end request audit

- Base commit `bab0341b5ee4b11cf852d72d3122dcadedf04776`
- Run `node pypsa-gui/frontend/scripts/query-key-audit.mjs pypsa-gui/frontend/src`
Two serial runs were byte-identical. Static source audit only; no browser measurement or production change.

## Counts

753 source query places and mapped templates; 695 URLs resolved (92.3%); 216 unresolved records. Unresolved records are separately listed in JSON and are not findings.

| Finding | Groups | Places |
|---|---:|---:|
| URL pattern under multiple key roots | 10 | 261 |
| Root freshness/poll option drift | 38 | 537 |
| Fast or unbounded polling | 1 | 33 |
| Project URL without `nk` | 1 | 79 |
| API request outside React Query | 0 | 0 |

## Highest-volume cases

The ten largest groups per grouped finding are ranked by source place count, with a representative location. For single groups the first ten places by path and line are listed. The JSON retains all places.

- **URL roots, ranks 1–5:** `/api/network/{}` (96, `catalogue/ConnectionsInput.tsx:29`), `/api/projects/{}/sites` (96, `catalogue/ConnectionsInput.tsx:29`), `/api/simulation/solver_config` (26, `layout/properties/cardKit.tsx:404`), `/api/simulation/status` (21, `components/ChatLaunchGreeting.tsx:128`), `/api/projects/{}/eh_template` (9, `components/series/LoadSeriesEditor.tsx:144`).
- **URL roots, ranks 6–10:** `/api/network/timeseries/{}/{}` (4, `layout/properties/cardKit.tsx:797`), `/api/network/asset_schema/{}/units/{}` (3, `components/gridReadiness/ConnectionLimits.tsx:206`), `/api/auth/org-members` (2, `components/memory/MemoryDialog.tsx:98`), `/api/results/lines` (2, `pages/results/LoadFlow.tsx:117`), `/api/results/prices` (2, `pages/results/LoadFlow.tsx:134`).
- **Option drift, ranks 1–5:** `results` (130, `components/CanvasResultsContext.tsx:168`), `buses` (28, `components/CommandPalette.tsx:319`), `projects` (25, `App.tsx:309`), `generators` (24, `components/CanvasResultsContext.tsx:334`), `links` (24, `catalogue/ConnectionsInput.tsx:29`).
- **Option drift, ranks 6–10:** `storage_units` (22, `components/CanvasResultsContext.tsx:356`), `loads` (20, `components/CanvasResultsContext.tsx:338`), `simulationStatus` (20, `components/ChatLaunchGreeting.tsx:128`), `investmentPeriods` (17, `components/VintagePeriodBoundsModal.tsx:49`), `commercial` (16, `pages/commercial/CommercialShell.tsx:112`).
- **Polling (33 places):** `App.tsx:309`, `components/ChatPanel.tsx:1684`, `components/CrashRecoveryBanner.tsx:25`, `components/memory/DreamReview.tsx:21`, `components/StatusBar.tsx:52`, `frame/useSave.ts:66`, `hooks/useProjectMismatchDetection.ts:40`, `hooks/useResultsStatus.ts:50`, `hooks/useSolveQueue.ts:37`, `layout/AppHeader.tsx:236`.
- **Project key scope (79 places):** `components/CommandPalette.tsx:407`, `components/flowScope/useFlowScope.ts:16`, `components/series/DefaultsReview.tsx:42`, `components/series/LoadSeriesEditor.tsx:106`, `components/series/LoadSeriesEditor.tsx:144`, `components/series/RenewableTuner.tsx:26`, `components/series/SeriesKit.tsx:123`, `components/series/SeriesKit.tsx:161`, `components/series/SeriesKit.tsx:191`, `components/series/useSeriesFields.ts:29`.
- **Outside React Query:** none found.

Three places were hand-checked for each nonempty finding kind. The review case `hooks/useProjectMismatchDetection.ts:40` is included: root `meta`, `/api/network/meta`, and its reachable 1,000 ms confirm interval. The map template at `components/series/useSeriesFields.ts:29` is reported with known options and unresolved cardinality.

## Probably meant; inspect before consolidating

The `/api/network/{}` group combines different equipment resources passed to `equipmentRows`. Its conditional `/api/projects/{}/sites` read checks stale footprints after an equipment response (`api/network.ts:24`). The `/api/network/timeseries/{}/{}` group may represent distinct component and attribute pairs (`api/network.ts:375`). All groups remain visible because normalization removes parameter values and does not prove cache equivalence.

## Shared fixes to consider

- Same URL under multiple roots: use one shared key factory that carries every data-shaping parameter.
- Option drift: centralize freshness and polling defaults per root.
- Polling: share an interval rule that stops when work is no longer active.
- Project keys: scope project-owned responses through `nk(projectId, root, ...)`.
- Direct component/effect requests: move reads behind shared query hooks.

Limitations: TypeScript-only inference; unresolved or ambiguous cases stay listed, and mapped `useQueries` rows represent one template, not runtime cardinality.
