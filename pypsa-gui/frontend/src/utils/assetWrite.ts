/**
 * The Asset-write module (see CONTEXT.md → "Asset write").
 *
 * Owns the idiom every asset update must follow — and, first, the piece whose
 * absence was a live defect: cache invalidation after chat tool mutations.
 * ChatPanel invalidated only meta/simulationStatus/snapshots on project
 * rebind; none of the 64 mutating chat tools invalidated any component query,
 * so a chat edit followed by any manual edit of the same asset spread the
 * STALE cached row into the PUT and the backend's remove+add cycle silently
 * reverted the agent's work.
 *
 * Grilled 2026-08-14 (docs/superpowers/plans/2026-08-14-asset-write-chokepoint.md):
 *  1. this table ships with the defect fix and the chokepoint grows from it;
 *  2. invalidation is tier-keyed and blanket — no per-tool mapping to rot;
 *  3. cache miss is fetch-then-spread (Task 3);
 *  4. updates only.
 */
import type { QueryClient } from '@tanstack/react-query'

import { networkApi, type CostBasis } from '../api/network'
import { useMapLayoutStore } from '../pages/mapLayoutStore'
import { useSitesStore } from '../site3d/sitesStore'
import { nk } from './queryKeys'
import { componentLabel } from './componentLabels'

/**
 * Every query-key root whose rows a mutating chat tool (or any asset write)
 * can change. One entry per component class in `networkApi`'s update surface,
 * plus `meta` (component counts render in the status bar).
 *
 * NOT here: `snapshots` / `simulationStatus` — project-lifecycle families with
 * their own invalidation sites (ChatPanel's project_rebound handler).
 */
export const COMPONENT_QUERY_ROOTS = [
  'buses',
  'carriers',
  'lines',
  'links',
  'generators',
  'storage_units',
  'stores',
  'loads',
  'transformers',
  'shunt_impedances',
  // An asset's per-bus cost units (hooks/useAssetSchema): a write to the asset or its bus can change them.
  'assetUnits',
  // Writable by the generic `update_component` / `delete_component` chat
  // tools (chat_tools_schema `_COMP_UPDATE_ROUTES` / `_COMP_DELETE_ROUTES`
  // both list it) and cached by SolverSettings, so a chat edit to a CO2 cap
  // went stale exactly like a component edit did. Found by the derived
  // sibling-path test, not by inspection — this list is a hand-written
  // allowlist and could only ever contain classes someone remembered.
  'global_constraints',
  'meta',
  // The project flow's section states (`api/flow.ts`, B1) are read from the
  // network, so every asset write refreshes them.
  'flow',
  // Capacity expansion's unit costs (`GET /simulation/asset_costs`), read from the assets' own columns.
  'asset_costs',
] as const

export type ComponentRoot = (typeof COMPONENT_QUERY_ROOTS)[number]

/**
 * Does a chat tool with this safety tier mutate network state?
 *
 * `read` is the only non-mutating tier in the backend's vocabulary
 * (read/write/destructive/execution/execution_long_running — the `Safety:`
 * markers in chat_tools_schema.py, maintained because they gate confirmation
 * cards). Anything else — including an ABSENT tier, e.g. a `tool_result`
 * whose `tool_request` frame was never seen — counts as mutating, because
 * the failure modes are asymmetric: a spurious refetch costs a GET, a missed
 * invalidation silently reverts the agent's work.
 */
export function isMutatingTier(tier: string | undefined | null): boolean {
  return tier !== 'read'
}

/**
 * Blanket-invalidate every component-level query family for `project`.
 * Deliberately NOT surgical: a per-tool → per-class mapping would be a new
 * 64-row drift surface of exactly the kind that caused the defect this
 * closes. Chat mutations are rare; React Query dedupes refetches for
 * mounted queries.
 */
export function invalidateAssetQueries(qc: QueryClient, project: string | null): void {
  for (const root of COMPONENT_QUERY_ROOTS) {
    // Invalidate by the BARE root, not `nk(project, root)`. `nk` produces
    // `[root, project]` and React Query matches by PREFIX, so a
    // project-qualified key cannot reach a flat `[root]` one — the shorter
    // key is a prefix of ours, not the reverse. SolverSettings still caches
    // `['global_constraints']` flat (it predates `nk`), so the qualified form
    // left it stale after every chat edit. The bare root prefix-matches BOTH
    // `[root]` and `[root, <any project>]`.
    //
    // Widening past the current project is deliberate and cheap: a chat turn
    // can rebind the active project mid-flight (`project_rebound`), so the
    // namespace that needs refreshing is not reliably the one passed in.
    qc.invalidateQueries({ queryKey: [root] })
  }
  // `project` is kept in the signature because callers legitimately know it
  // and a future surgical mode will want it; it is intentionally unused here.
  void project
}

/** An asset row as the chokepoint sees it: a name plus whatever the class carries. */
type AssetRow = { name: string } & Record<string, unknown>

/** One row of the per-class dispatch table: how to list and how to PUT. */
type Endpoints = {
  get: () => Promise<AssetRow[]>
  put: (name: string, body: AssetRow, basis?: CostBasis) => Promise<unknown>
}

/**
 * Widen a class's typed api pair to the chokepoint's row-agnostic shape.
 * The casts are safe because both sides are the SAME runtime functions —
 * per-class typing is enforced where it means something: at the call site
 * (a typed `Partial<Generator>` patch) and inside networkApi itself. The
 * chokepoint's job is the idiom, not the field vocabulary.
 */
function ep<G extends { name: string }, P>(
  get: () => Promise<G[]>,
  put: (name: string, body: P, basis?: CostBasis) => Promise<unknown>,
): Endpoints {
  return {
    get: get as unknown as Endpoints['get'],
    put: put as unknown as Endpoints['put'],
  }
}

/**
 * `meta` is a roll-up, not a writable class, so the update surface is the
 * table below rather than COMPONENT_QUERY_ROOTS itself.
 */
const ENDPOINTS = {
  buses:         ep(networkApi.getBuses,        networkApi.updateBus),
  carriers:      ep(networkApi.getCarriers,     networkApi.updateCarrier),
  lines:         ep(networkApi.getLines,        networkApi.updateLine),
  links:         ep(networkApi.getLinks,        networkApi.updateLink),
  generators:    ep(networkApi.getGenerators,   networkApi.updateGenerator),
  storage_units: ep(networkApi.getStorageUnits, networkApi.updateStorageUnit),
  stores:        ep(networkApi.getStores,       networkApi.updateStore),
  loads:         ep(networkApi.getLoads,        networkApi.updateLoad),
  transformers:  ep(networkApi.getTransformers, networkApi.updateTransformer),
  shunt_impedances: ep(networkApi.getShuntImpedances, networkApi.updateShuntImpedance),
}

export type WritableRoot = keyof typeof ENDPOINTS

/** Query-key root → the PyPSA class the sidecars key their entries by. */
const ROOT_CLASS: Record<WritableRoot, string> = {
  buses: 'Bus',
  carriers: 'Carrier',
  lines: 'Line',
  links: 'Link',
  generators: 'Generator',
  storage_units: 'StorageUnit',
  stores: 'Store',
  loads: 'Load',
  transformers: 'Transformer',
  shunt_impedances: 'ShuntImpedance',
}

/**
 * A rename through the PUT re-keys two sidecars on the server
 * (`map_layout.json` routes, `sites.json` placements — `network_crud.py`'s
 * `_rename_map_route` / `_rename_site_placement`), but the frontend stores
 * cache both documents and PUT them whole on their next debounced write. A
 * cache still holding the OLD key would overwrite the server's re-keyed
 * route or placement with the stale one — the M1 ledger's stale-document
 * gap. Re-key the caches here, at the one place every rename passes.
 * Each store returns false (and writes nothing) when it holds no entry.
 */
export function rekeySidecarsAfterRename(
  project: string | null, cls: WritableRoot, oldName: string, newName: string,
): void {
  if (oldName === newName) return
  const klass = ROOT_CLASS[cls]
  useMapLayoutStore.getState().renameRoute(project, klass, oldName, newName)
  useSitesStore.getState().renamePlacement(project, klass, oldName, newName)
}

/** The words a card's error toast shows when the asset is gone (deleted in another tab, an undo, a restore). */
const gone = (cls: WritableRoot, name: string) =>
  `${componentLabel(ROOT_CLASS[cls])} “${name}” is no longer in the network: reopen the card to see its current state.`

/**
 * The Asset-write chokepoint: fetch → spread → PUT → invalidate.
 *
 * The backend's `_update_component` is remove+add — any field the PUT omits
 * resets to its Pydantic default (the B1/B2 corruption class). Every caller
 * therefore hands over a PATCH of what changed, and this function owns the
 * spread of the full current row underneath it.
 *
 * Cache miss is fetch-then-spread (ruling 3): `ensureQueryData` returns the
 * cached list or fetches it, so the miss case stops existing rather than
 * being handled — no throw-on-cold-cache, no closure fallback, and the
 * bare-fields PUT is unrepresentable through this path. An error here means
 * the asset genuinely does not exist in the current network.
 */
export async function updateAsset<T extends { name: string } = AssetRow>(
  qc: QueryClient,
  project: string | null,
  cls: WritableRoot,
  name: string,
  // Either the patch itself, or a BUILDER given the current row — for
  // mappings whose fallbacks need `current` (nf(form, 'p_nom',
  // current.p_nom) in the PropertiesPanel cards). The builder keeps that
  // per-form knowledge at the call site; the chokepoint still owns fetch,
  // spread, PUT and invalidation either way.
  //
  // NoInfer: without it TS infers T from the patch literal itself ({p_nom:1}
  // fails the name-constraint and collapses T to {name: string}, rejecting
  // every real field). T comes only from explicit annotation —
  // updateAsset<Generator>(...) for field-checked call sites — and defaults
  // to the open AssetRow for untyped ones.
  patch: Partial<NoInfer<T>> | ((current: NoInfer<T>) => Partial<NoInfer<T>>),
  // The basis the typed costs were scaled under (`costBasisOf(schema)`): the server refuses the write when the
  // asset's bus, as it will be stored, says otherwise, so a stale unit can never store a cost x1000 off (05d).
  // `initial`: what the SAME builder returns for the form's initial values (taken when the editor opened). The user's
  // change is then the keys where the patch differs from it, compared exactly: both sides went through the same
  // scaling, so an untouched field is bit-equal however the form holds it. Without it (a plain patch) the base is
  // the cached row.
  opts?: { costBasis?: CostBasis; initial?: Partial<NoInfer<T>> },
): Promise<unknown> {
  const e = ENDPOINTS[cls]
  const key = nk(project, cls)
  const warm = qc.getQueryData<AssetRow[]>(key) !== undefined
  const rows = await qc.ensureQueryData({ queryKey: key, queryFn: e.get })
  const base = rows.find((r) => r.name === name)
  if (!base) {
    throw new Error(gone(cls, name))
  }
  // The rows really are T (getGenerators returns Generator[]); the table
  // widened them to AssetRow at its seam, so narrow back at this one.
  const resolved = (typeof patch === 'function' ? patch(base as unknown as T) : patch) as Record<string, unknown>
  // 05g: the cached row (and the form built from it) can be older than the network: a restore, an undo or another
  // tab changed the asset after the cache was filled. PUTting the cached row would write those columns back. So the
  // user's change is only what differs from the base the form was built on, and it goes onto the FRESH row. A cold
  // cache was just fetched: nothing to rebase. A failed fresh read stops the save rather than writing stale columns.
  const current = warm
    ? (await qc.fetchQuery({ queryKey: key, queryFn: e.get, staleTime: 0 })).find((r) => r.name === name)
    : base
  if (!current) {
    throw new Error(gone(cls, name))
  }
  // An explicit `undefined` is the builder's way to keep a derived column out of the PUT (omitDerived): it stays.
  const against = (opts?.initial ?? base) as Record<string, unknown>
  const changed = warm
    ? Object.fromEntries(Object.entries(resolved).filter(([k, v]) => v === undefined || !(k in against) || !Object.is(against[k], v)))
    : resolved
  // Return the PUT's response body: some endpoints answer with more than an
  // ack (updateBus carries a `rescale` preview the Bus card must ingest),
  // and a chokepoint that swallowed it would silently drop that behaviour.
  const body = { ...current, ...changed }
  const resp = opts?.costBasis ? await e.put(name, body, opts.costBasis) : await e.put(name, body)
  invalidateAssetQueries(qc, project)
  // The backend answers `{name: <new name>}`; the patch's `name` is what was
  // asked. Either says a rename happened, and the sidecar caches follow.
  const renamed = (resp as { name?: unknown } | null)?.name ?? (resolved as { name?: unknown }).name
  if (typeof renamed === 'string' && renamed !== name) rekeySidecarsAfterRename(project, cls, name, renamed)
  return resp
}
