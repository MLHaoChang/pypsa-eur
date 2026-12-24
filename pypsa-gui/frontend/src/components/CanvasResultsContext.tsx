import { createContext, useContext, useEffect, useMemo, type ReactNode } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useUIStore } from '../store/uiStore'
import { nk } from '../utils/queryKeys'
import { networkApi } from '../api/network'
import { resultsApi, type TSRange, type ResultSource } from '../api/simulation'
import { chooseChunk, chunkBounds, horizonOf, localRow } from '../pages/results/chunking'
import type { Generator, Load, Line as LineT, Link as LinkT, StorageUnit, Store, Transformer as TransformerT } from '../api/types'
import { cssVar, readToken } from '../utils/cssTokens'
import { isRenewableCarrier, type TSPayload } from '../pages/results/shared'
import { periodAt, periodEffectiveCap, withStudySizes, type VintageResults } from '../site3d/capacity'

// ── Per-snapshot results overlay context ──────────────────────────────────────
// One provider, one shape, two consumers (BusNode and EditableEdge).
// Computes once per snapshot change and exposes:
//   • enabled — should consumers render the overlay at all?
//   • idx / iso — which snapshot is selected (for display)
//   • byBus  — name → {gen, load} (MW) at this snapshot
//   • byLine — name → {p0, loadingPct, sNom} at this snapshot
//
// Pulls from the same /api/results/* endpoints used by the Results panel, so
// no new backend work needed. Aggregates per-bus by walking generators/loads
// and looking up each one in the result DataFrames.

interface OverlayData {
  enabled: boolean
  idx: number
  iso: string
  // The physical quantity currently displayed for line overlays.
  // 'p' is the default. 'q' is only meaningful when AC PF has run; the
  // canvas toggle UI is hidden otherwise (no Q data available).
  kind: 'p' | 'q'
  // Top-level totals at this snapshot (Σ across every carrier on the bus).
  // `byCarrier` breaks the same numbers down per load/generator carrier so
  // a TopologyCanvas can render a stacked-donut bus indicator showing each
  // carrier's share. Backwards-compatible — every existing consumer reads
  // `gen` + `load`; only the new per-carrier indicator looks at byCarrier.
  byBus: Map<string, {
    gen: number
    load: number
    byCarrier: Map<string, { gen: number; load: number }>
  }>
  // p0 is active power (MW), q0 is reactive (MVAr) — null when not loaded.
  // EditableEdge picks `kind === 'q' ? q0 : p0` for the display value.
  byLine: Map<string, { p0: number; q0: number | null; loadingPct: number; sNom: number }>
  // Per-transformer p0 (MW at bus0) and loading against s_nom(_opt), from
  // `/results/transformers` (plan 1 A3; the 3D view fetches the same series
  // under the same query key, so the cache is shared). Same shape as byLine
  // (q0 always null — no reactive series is served for transformers) so the
  // edge chip is one code path. Transformers used to be looked up in the
  // Lines map and never showed their flow.
  byTransformer: Map<string, { p0: number; q0: number | null; loadingPct: number; sNom: number }>
  // Per-Link active flow at this snapshot. `p0` is signed MW at bus0
  // (positive = flowing bus0 → bus1, i.e. consume at bus0, produce at
  // bus1 × efficiency). `loadingPct` = |p0| / p_nom × 100 (using
  // p_nom_opt when available). `carrier`, `bus0`, `bus1` are surfaced so
  // canvas consumers can colour / label the link without joining back
  // to the Link DataFrame. Empty when no link result data is loaded.
  byLink: Map<string, {
    p0: number
    loadingPct: number
    pNom: number
    carrier: string
    bus0: string
    bus1: string
  }>
  // Summed dispatch per (bus, category) group. Key is `${busName}|${category}`
  // where category is one of 'Thermal' | 'Renewables' | 'Storage' | 'Load'.
  // Value is MW at the current snapshot. Sign convention follows PyPSA's
  // per-component result tables:
  //   • generators (Thermal / Renewables) → positive = injection
  //   • loads (Load)                      → positive = consumption
  //   • storage (StorageUnit + Store)     → positive = discharge, negative = charge
  // Consumers (AssetGroupNode) render an arrow + magnitude based on the sign.
  byAssetGroup: Map<string, number>
  // SoC % per Storage group (0..100). Only populated for keys whose
  // category is 'Storage' and whose underlying assets have a known energy
  // capacity. Aggregated as Σenergy / Σcapacity when a group mixes both
  // storage_units and stores so the single number reflects the whole bucket.
  byAssetGroupSoC: Map<string, number>
  // Per-(bus, category) effective TOTAL CAPACITY (MW) for the selected
  // snapshot's investment period. Includes parent.p_nom + Σ vintage.p_nom_opt
  // for every vintage with build_year ≤ snapshot.period. Used by the
  // asset-group label so the displayed "300 MW" → "593 MW" when a vintage
  // built in 2028 becomes active. Falls back to current p_nom_opt (the
  // aggregated horizon-end value) when vintage_results aren't available
  // or the snapshot index isn't multi-period.
  byAssetGroupCapacity: Map<string, number>
  // Per COMPONENT, what the group maps say per group (plan 1 A2: the
  // schematic's individual asset nodes). Key `${Class}:${name}` — the key
  // the 3D view's states use too. Built from the same chunks, no new
  // endpoint. `dispatchMW` follows the per-class sign convention above (a
  // Link: p0, positive = drawing from bus0); `socPct` only for storage with
  // a known energy capacity; `capacity` is the period-effective p_nom (a
  // Store: e_nom), the number the node label shows instead of the installed
  // sizing figure.
  byAsset: Map<string, AssetOverlay>
}

export interface AssetOverlay {
  cls: 'Generator' | 'Load' | 'StorageUnit' | 'Store' | 'Link'
  dispatchMW: number | null
  socPct: number | null
  capacity: number | null
}

const EMPTY: OverlayData = {
  enabled: false, idx: 0, iso: '', kind: 'p',
  byBus: new Map(), byLine: new Map(), byLink: new Map(), byTransformer: new Map(),
  byAssetGroup: new Map(), byAssetGroupSoC: new Map(),
  byAssetGroupCapacity: new Map(), byAsset: new Map(),
}

/** Exported for component tests that render one overlay consumer with a hand-built value. */
export const CanvasResultsContext = createContext<OverlayData>(EMPTY)
export type { OverlayData }
export const useCanvasResults = () => useContext(CanvasResultsContext)

// Backend's ts_payload returns `periods` as a separate int[] alongside
// `index` (string[]) for multi-period results — see
// services/serialization.py::ts_payload. Single-period results have no
// `periods` key.
//
// `range` describes what was actually served (services/serialization.py::
// slice_ts) — present only on ranged responses. Absent means the payload is
// the whole series, the pre-range shape unconverted callers still receive.
// `TSPayload` (with its `range` field) is the canonical shared.tsx type —
// imported above rather than redeclared here, so this provider and every
// Results tab agree on one shape.

// Build a lookup for a single snapshot row of a TSPayload, mapping each column
// name to its numeric value. Returns null when the row index is out of range.
function rowMap(ts: TSPayload | null | undefined, row: number): Map<string, number> | null {
  if (!ts || row < 0 || row >= ts.data.length) return null
  const r = ts.data[row]
  const m = new Map<string, number>()
  ts.columns.forEach((c, i) => {
    const v = r[i]
    if (Number.isFinite(v)) m.set(c, v)
  })
  return m
}

// A single-row probe: cheapest possible request that still returns the
// payload's `columns` (for width) and `range.total` (for horizon length).
const PROBE: TSRange = { from: 0, to: 0 }

/**
 * One result series, fetched as an aligned chunk around the scrubber.
 *
 * Two queries per series. The PROBE asks for a single row; its response
 * carries the full `columns` array and `range.total`, which is everything
 * needed to size the chunk. It costs a few KB, is cached forever
 * (`staleTime: Infinity`), and reuses the range parameter rather than
 * needing a metadata endpoint.
 *
 * The chunk MUST be derived per series: `line_reactive` is far narrower than
 * `generators`, and one shared size would size every request by whichever
 * series happened to be probed first.
 */
function useChunkedSeriesQuery(
  name: string,
  fetch: (source: ResultSource, range?: TSRange) => Promise<TSPayload | null>,
  opts: ChunkedSeriesOpts,
) {
  const { project, source, idx, enabled, prefetchNext = false } = opts

  const probeQuery = useQuery({
    queryKey: nk(project, 'results', name, source, 'probe'),
    queryFn: () => fetch(source, PROBE),
    enabled,
    staleTime: Infinity,
  })
  const probe = probeQuery.data

  const total = probe?.range?.total ?? 0
  const chunk = useMemo(
    () => chooseChunk(probe?.columns.length ?? 0, total),
    [probe?.columns.length, total],
  )
  const bounds = useMemo(() => {
    // `resultsSnapshotIdx` is a persisted, unbounded index (uiStore doesn't
    // know the current project's snapshot count — see CLAUDE.md "Snapshot
    // index clamping in store") — an index of 8760 can survive into a
    // 24-snapshot project. Clamp to this series' own horizon BEFORE
    // computing bounds; otherwise `chunkBounds` returns an out-of-range
    // window, the server answers an empty frame, and every series renders
    // blank for a wasted round-trip until the index self-corrects.
    const clampedIdx = Math.max(0, Math.min(idx, total - 1))
    // `total === 0` (no probe response yet, or a genuinely empty series):
    // short-circuit rather than call `chunkBounds(idx, chunk, 0)`.
    // `chooseChunk(assetCount, 0)` always returns 1 (horizon clamps to
    // `Math.max(1, 0)`), so without this guard `bounds.from` tracks the raw
    // scrubber index 1:1 — the query KEY changes on every scrub step and
    // mints an inert cache entry per index per series. The query below is
    // already `enabled: total > 0` so nothing fetches either way; this just
    // stops the churn.
    if (total === 0) return { from: 0, to: 0 }
    // `chunkBounds`' third argument (`clampTo`) would stop a chunk crossing
    // an investment-period boundary — but the period selection
    // (SnapshotPicker's `activeRange`, derived from a component-local
    // `useState`) isn't shared store state today, so there is nothing here
    // to clamp against. Deliberately omitted, not forgotten: the canvas
    // reads exactly one row, offset by this payload's own `range.from` (see
    // `localIdx` below), so a chunk that happens to span a period boundary
    // just carries some rows the user isn't currently looking at — never
    // rendered, never mislabelled. Revisit once period selection moves into
    // shared state.
    return chunkBounds(clampedIdx, chunk, total)
  }, [idx, chunk, total])

  // `bounds.from` is what makes the cache work: identical for every index
  // inside a chunk, different across a boundary.
  const queryKey = nk(project, 'results', name, source, bounds.from)
  const query = useQuery({
    queryKey,
    queryFn: () => fetch(source, bounds),
    enabled: enabled && total > 0,
  })

  // Opt-in (the 3D view): fetch the next chunk while the scrubber is in the
  // last tenth of this one, so playback does not stall at the boundary.
  const qc = useQueryClient()
  const nearEnd = prefetchNext && enabled && total > 0 && bounds.to < total - 1 &&
    Math.max(0, Math.min(idx, total - 1)) >= bounds.to - Math.max(1, Math.floor((bounds.to - bounds.from + 1) / 10))
  useEffect(() => {
    if (!nearEnd) return
    const next = chunkBounds(bounds.to + 1, chunk, total)
    void qc.prefetchQuery({ queryKey: nk(project, 'results', name, source, next.from), queryFn: () => fetch(source, next) })
  }, [nearEnd, bounds.to, chunk, total, project, name, source, fetch, qc])
  return { query, probeQuery, queryKey, bounds, total }
}

interface ChunkedSeriesOpts {
  project: string | null
  source: ResultSource
  idx: number
  enabled: boolean
  /** Prefetch the next chunk near this one's end (default off: the schematic's behaviour is unchanged). */
  prefetchNext?: boolean
}

/** One result series' chunk around the scrubber (the canvases' overlay). Reads only `data`, so a fetch-state change does not re-render the caller. */
export function useChunkedSeries(
  name: string,
  fetch: (source: ResultSource, range?: TSRange) => Promise<TSPayload | null>,
  opts: ChunkedSeriesOpts,
): TSPayload | null | undefined {
  return useChunkedSeriesQuery(name, fetch, opts).query.data
}

export interface ChunkedSeriesMeta {
  data: TSPayload | null | undefined
  /** When the chunk was fetched (ms); 0 before. */
  dataUpdatedAt: number
  isFetching: boolean
  isError: boolean
  queryKey: unknown[]
  bounds: { from: number; to: number }
  /** The series' horizon (0 before the probe answers). */
  total: number
  /** The probe answered with no series (204) or failed: there is nothing to fetch. */
  absent: boolean
}

/** The same chunk and cache, plus when it was fetched (the 3D view rejects chunks older than a re-solve, spec §6.3). */
export function useChunkedSeriesMeta(
  name: string,
  fetch: (source: ResultSource, range?: TSRange) => Promise<TSPayload | null>,
  opts: ChunkedSeriesOpts,
): ChunkedSeriesMeta {
  const { query, probeQuery, queryKey, bounds, total } = useChunkedSeriesQuery(name, fetch, opts)
  const absent = !probeQuery.isFetching && (probeQuery.isError || (probeQuery.isSuccess && total === 0))
  return { data: query.data, dataUpdatedAt: query.dataUpdatedAt, isFetching: query.isFetching, isError: query.isError, queryKey, bounds, total, absent }
}

export function CanvasResultsProvider({ children }: { children: ReactNode }) {
  const { resultsOverlayEnabled, resultsSnapshotIdx, resultSource, flowOverlayKind, currentProject } = useUIStore()

  // Fetch whenever the overlay is on. The provider is mounted by whichever
  // canvas is active (blank schematic OR satellite/hybrid map) — never both —
  // so there's no double-fetch, and the two canvases share the exact same
  // per-snapshot result aggregation.
  const enableQueries = resultsOverlayEnabled
  // Reactive flow is only fetched when the user is on the AC PF source AND
  // explicitly switches to the Q view. Otherwise we save the round-trip.
  const needReactive = enableQueries && resultSource === 'ac_pf' && flowOverlayKind === 'q'

  // Each series is fetched as an aligned chunk around the scrubber rather
  // than in full — see useChunkedSeries above. `common` is a fresh object
  // literal every render, which is fine: every field is a primitive or
  // already-memoised value, and useQuery keys off `queryKey`, not the
  // options object's identity.
  const common = {
    project: currentProject,
    source: resultSource,
    idx: resultsSnapshotIdx,
    enabled: enableQueries,
  }

  const gensTS  = useChunkedSeries('generators',       resultsApi.getGeneratorResults,       common)
  const loadTS  = useChunkedSeries('loads',             resultsApi.getLoadResults,            common)
  const linesTS = useChunkedSeries('lines',             resultsApi.getLineResults,            common)
  // Link active power (p0 at bus0, signed). Backend serves the same shape
  // as /results/lines — {index, columns: link_names[], data: number[][]}.
  // Needed for the playback overlay to animate H2 / heat / DC link flows
  // alongside the line flows the canvas already animates. Enabled on the
  // same gate; no extra round-trip when the overlay is off.
  const linksTS = useChunkedSeries('links',             resultsApi.getLinkResults,            common)
  // Transformer p0 (A3). The series name is the query-key segment, the same
  // one site3d/useSiteResults uses, so the two views share one cache entry.
  const trsTS   = useChunkedSeries('transformers',      resultsApi.getTransformerResults,     common)
  // Storage / store dispatch — same shape as the other TS payloads
  // (index/columns/data). Sign: positive = discharge (injection), negative
  // = charge (consumption). State of charge is fetched separately below so
  // we can render an SoC % alongside the dispatch arrow for BESS cards.
  const storageDispatchTS = useChunkedSeries('storage_dispatch', resultsApi.getStorageDispatchResults, common)
  const storeDispatchTS   = useChunkedSeries('store_dispatch',   resultsApi.getStoreDispatchResults,   common)
  // Energy state for SoC %:
  //   • storage_units → state_of_charge (MWh) / (max_hours × p_nom)
  //   • stores        → e (MWh)              / e_nom
  // Aggregated together when a single (bus, Storage) group mixes both.
  const storageSoCTS  = useChunkedSeries('storage',      resultsApi.getStorageResults,     common)
  const storeEnergyTS = useChunkedSeries('store_energy', resultsApi.getStoreEnergyResults, common)
  // Reactive line flow — only fetched when actually needed (Q view + AC PF).
  // Keyed separately so flipping the Q toggle on doesn't invalidate the P
  // query (the P series stays valid for loading-% colouring). `needReactive`
  // is only true when resultSource is already 'ac_pf', so `common.source`
  // is correct here without an override.
  const linesReactiveTS = useChunkedSeries(
    'line_reactive', resultsApi.getLineReactive, { ...common, enabled: needReactive },
  )

  const { data: generatorsRead = [] } = useQuery({
    queryKey: nk(currentProject, 'generators'), queryFn: networkApi.getGenerators,
    enabled: enableQueries,
  })
  const { data: loads = [] } = useQuery({
    queryKey: nk(currentProject, 'loads'), queryFn: networkApi.getLoads,
    enabled: enableQueries,
  })
  const { data: linesRead = [] } = useQuery({
    queryKey: nk(currentProject, 'lines'), queryFn: networkApi.getLines,
    enabled: enableQueries,
  })
  // Link metadata for per-link aggregation. Used to look up bus0 / bus1 /
  // carrier / p_nom when joining against linksTS for the overlay.
  const { data: linksRead = [] } = useQuery({
    queryKey: nk(currentProject, 'links'), queryFn: networkApi.getLinks,
    enabled: enableQueries,
  })
  const { data: transformersRead = [] } = useQuery({
    queryKey: nk(currentProject, 'transformers'), queryFn: networkApi.getTransformers,
    enabled: enableQueries,
  })
  const { data: storageUnitsRead = [] } = useQuery({
    queryKey: nk(currentProject, 'storage_units'), queryFn: networkApi.getStorageUnits,
    enabled: enableQueries,
  })
  const { data: storesRead = [] } = useQuery({
    queryKey: nk(currentProject, 'stores'), queryFn: networkApi.getStores,
    enabled: enableQueries,
  })

  // Per-vintage build results. Lets the asset-group label show the
  // CORRECT effective capacity for the selected snapshot's period —
  // e.g. a Solar2@2028 vintage with p_nom_opt=293 only contributes to
  // Solar2's effective MW when the snapshot's period is ≥ 2028. Without
  // this lookup the label always shows the horizon-end aggregated p_nom
  // (593 MW), which is misleading when scrubbing through 2026 hourlies.
  const { data: vintageResultsRaw } = useQuery({
    queryKey: nk(currentProject, 'results', 'vintage_results'),
    queryFn: () => networkApi.listVintageResults(),
    enabled: enableQueries,
  })

  const study = vintageResultsRaw?.study
  const studySizes = study?.sizes

  const value = useMemo<OverlayData>(() => {
    const generators = withStudySizes(generatorsRead, studySizes?.Generator, 'p_nom')
    const lines = withStudySizes(linesRead, studySizes?.Line, 's_nom')
    const links = withStudySizes(linksRead, studySizes?.Link, 'p_nom')
    const transformers = withStudySizes(transformersRead, studySizes?.Transformer, 's_nom')
    const storageUnits = withStudySizes(storageUnitsRead, studySizes?.StorageUnit, 'p_nom')
    const stores = withStudySizes(storesRead, studySizes?.Store, 'e_nom')
    const ts = (gensTS as TSPayload | null) ?? null
    const lts = (loadTS as TSPayload | null) ?? null
    const lints = (linesTS as TSPayload | null) ?? null
    const lkts = (linksTS as TSPayload | null) ?? null
    const trts = (trsTS as TSPayload | null) ?? null
    if (!enableQueries || (!ts && !lts && !lints && !lkts && !trts)) return EMPTY

    // `horizonOf` (pages/results/chunking.ts) is the HORIZON — the series'
    // true snapshot count — as opposed to `data.length`, which is only the
    // chunk that happened to be fetched. Clamping against the chunk (the
    // pre-chunking behaviour) would silently render the WRONG snapshot's
    // flows: asking for snapshot 5000 would clamp to a chunk length of e.g.
    // 167 and render row 167's flows labelled as snapshot 5000's. Pull from
    // whichever TS payload arrived first — handles link-only networks (no
    // Lines or Generators) gracefully.
    const horizon = horizonOf([ts, lts, lints, lkts, trts])
    if (horizon === 0) return EMPTY
    const idx = Math.max(0, Math.min(resultsSnapshotIdx, horizon - 1))

    // Each payload is probed and chunked independently (see
    // useChunkedSeries), so two payloads can sit on different chunks at the
    // same snapshot index — the global→local offset must be computed PER
    // PAYLOAD, not once. `rowMap` already returns null for a chunk-local
    // index outside that payload's rows, which renders nothing for it — the
    // safe failure — rather than a neighbouring row's numbers under this
    // snapshot's label.
    const localIdx = (p: TSPayload | null) => localRow(p, idx)
    const iso = ts?.index[localIdx(ts)] ?? lts?.index[localIdx(lts)]
      ?? lints?.index[localIdx(lints)] ?? lkts?.index[localIdx(lkts)] ?? trts?.index[localIdx(trts)] ?? ''

    const gMap = rowMap(ts, localIdx(ts))
    const lMap = rowMap(lts, localIdx(lts))
    const linMap = rowMap(lints, localIdx(lints))

    // Per-bus aggregation: walk every generator / load, sum power into its
    // bus AND into the per-carrier sub-bucket so the new stacked-donut
    // bus indicator on TopologyCanvas can render each carrier's slice
    // without re-aggregating in the consumer.
    //
    // Carrier-naming convention: pulled raw from the component's own
    // `.carrier` field, blank → `'unspecified'`. Consumers wanting alias
    // normalisation (battery / BESS / Li-Ion → 'battery') should pipe
    // through carrierAliases on read; the context stays carrier-agnostic
    // so it doesn't lose information.
    type BusEntry = { gen: number; load: number; byCarrier: Map<string, { gen: number; load: number }> }
    const byBus = new Map<string, BusEntry>()
    const getBusEntry = (bus: string): BusEntry => {
      const existing = byBus.get(bus)
      if (existing) return existing
      const fresh: BusEntry = { gen: 0, load: 0, byCarrier: new Map() }
      byBus.set(bus, fresh)
      return fresh
    }
    const bumpCarrier = (entry: BusEntry, carrier: string, dGen: number, dLoad: number) => {
      const key = (carrier ?? '').trim() || 'unspecified'
      const cur = entry.byCarrier.get(key) ?? { gen: 0, load: 0 }
      cur.gen  += dGen
      cur.load += dLoad
      entry.byCarrier.set(key, cur)
    }
    if (gMap) {
      for (const g of generators as Generator[]) {
        const v = gMap.get(g.name)
        if (v == null) continue
        const cur = getBusEntry(g.bus)
        cur.gen += v
        bumpCarrier(cur, g.carrier ?? '', v, 0)
      }
    }
    if (lMap) {
      for (const ld of loads as Load[]) {
        const v = lMap.get(ld.name)
        if (v == null) continue
        const cur = getBusEntry(ld.bus)
        cur.load += v
        bumpCarrier(cur, ld.carrier ?? '', 0, v)
      }
    }

    // Per-asset-group aggregation, mirroring TopologyCanvas's
    // buildAssetDescriptors split: Thermal / Renewables / Storage / Load.
    // Key = `${busName}|${category}` so AssetGroupNode can look up its own
    // value with just its data.busName + data.category — no need to pass the
    // asset name list around.
    const sdMap = rowMap(storageDispatchTS as TSPayload | null, localIdx(storageDispatchTS as TSPayload | null))
    const stMap = rowMap(storeDispatchTS as TSPayload | null, localIdx(storeDispatchTS as TSPayload | null))
    const byAssetGroup = new Map<string, number>()
    const bumpGroup = (busName: string, category: string, v: number) => {
      const k = `${busName}|${category}`
      byAssetGroup.set(k, (byAssetGroup.get(k) ?? 0) + v)
    }
    if (gMap) {
      for (const g of generators as Generator[]) {
        const v = gMap.get(g.name)
        if (v == null) continue
        bumpGroup(g.bus, isRenewableCarrier(g.carrier) ? 'Renewables' : 'Thermal', v)
      }
    }
    if (lMap) {
      for (const ld of loads as Load[]) {
        const v = lMap.get(ld.name)
        if (v == null) continue
        bumpGroup(ld.bus, 'Load', v)
      }
    }
    if (sdMap) {
      for (const s of storageUnits as StorageUnit[]) {
        const v = sdMap.get(s.name)
        if (v == null) continue
        bumpGroup(s.bus, 'Storage', v)
      }
    }
    if (stMap) {
      for (const s of stores as Store[]) {
        const v = stMap.get(s.name)
        if (v == null) continue
        bumpGroup(s.bus, 'Storage', v)
      }
    }

    // ── SoC % per Storage group ─────────────────────────────────────────
    // Σenergy / Σcapacity at this snapshot, expressed as a percentage.
    // Numerator: state_of_charge (MWh) for storage_units + e (MWh) for stores.
    // Denominator: max_hours × p_nom_opt (or p_nom) for storage_units +
    //              e_nom_opt (or e_nom) for stores. Use *_opt when present
    //              so post-solve expansion sizes the capacity correctly.
    const socMap = rowMap(storageSoCTS as TSPayload | null, localIdx(storageSoCTS as TSPayload | null))
    const eMap   = rowMap(storeEnergyTS as TSPayload | null, localIdx(storeEnergyTS as TSPayload | null))
    const socAcc = new Map<string, { energy: number; capacity: number }>()
    const bumpSoC = (busName: string, energy: number, capacity: number) => {
      if (!Number.isFinite(energy) || !Number.isFinite(capacity) || capacity <= 0) return
      const cur = socAcc.get(busName) ?? { energy: 0, capacity: 0 }
      cur.energy += energy
      cur.capacity += capacity
      socAcc.set(busName, cur)
    }
    if (socMap) {
      for (const s of storageUnits as StorageUnit[]) {
        const soc = socMap.get(s.name)
        if (soc == null) continue
        // p_nom_opt is set after solve when extendable; fall back to p_nom.
        const pNom = (s.p_nom_opt
          ?? s.p_nom ?? 0)
        const cap = (s.max_hours ?? 0) * pNom
        bumpSoC(s.bus, soc, cap)
      }
    }
    if (eMap) {
      for (const s of stores as Store[]) {
        const e = eMap.get(s.name)
        if (e == null) continue
        const cap = (s.e_nom_opt
          ?? s.e_nom ?? 0)
        bumpSoC(s.bus, e, cap)
      }
    }
    const byAssetGroupSoC = new Map<string, number>()
    for (const [bus, { energy, capacity }] of socAcc) {
      byAssetGroupSoC.set(`${bus}|Storage`, (energy / capacity) * 100)
    }

    // Per-line: |p0| + loading% relative to s_nom_opt (post-solve) or s_nom.
    // q0 from the reactive series, when loaded — `null` otherwise so the
    // consumer can hide the Q value in the edge tooltip.
    const qMap = rowMap(linesReactiveTS as TSPayload | null, localIdx(linesReactiveTS as TSPayload | null))
    const byLine = new Map<string, { p0: number; q0: number | null; loadingPct: number; sNom: number }>()
    if (linMap) {
      for (const ln of lines as LineT[]) {
        const p0 = linMap.get(ln.name)
        if (p0 == null) continue
        const q0 = qMap ? (qMap.get(ln.name) ?? null) : null
        const sNomOpt = ln.s_nom_opt
        const sNom = (sNomOpt && Number.isFinite(sNomOpt) && sNomOpt > 0)
          ? sNomOpt
          : (ln.s_nom ?? 0)
        const loadingPct = sNom > 0 ? Math.abs(p0) / sNom * 100 : 0
        byLine.set(ln.name, { p0, q0, loadingPct, sNom })
      }
    }

    // Per-transformer (A3): p0 and loading against s_nom_opt (post-solve) or
    // s_nom. Keyed by name like byLine; EditableEdge and the map's
    // transformer EditableLine read it instead of the Lines map.
    const trMap = rowMap(trts, localIdx(trts))
    const byTransformer = new Map<string, { p0: number; q0: number | null; loadingPct: number; sNom: number }>()
    if (trMap) {
      for (const tr of transformers as TransformerT[]) {
        const p0 = trMap.get(tr.name)
        if (p0 == null) continue
        const sNomOpt = tr.s_nom_opt
        const sNom = (sNomOpt && Number.isFinite(sNomOpt) && sNomOpt > 0) ? sNomOpt : (tr.s_nom ?? 0)
        byTransformer.set(tr.name, { p0, q0: null, loadingPct: sNom > 0 ? Math.abs(p0) / sNom * 100 : 0, sNom })
      }
    }

    // Per-link: same shape as byLine but for Link components. Animates H2
    // / heat / DC flows that the canvas already draws statically. The
    // backend's `/results/links` payload uses link names as columns and
    // p0 (bus0-side active power) as the per-row value — same convention
    // the Dispatch tab consumes for its DispatchStack. Multi-port links
    // (bus2 / bus3, e.g. waste-heat coupled heat pumps) still produce a
    // p0 entry; the secondary ports are exposed in /results/links_p1 etc.
    // (not consumed here — V1 covers the dominant flow direction only).
    const linkMap = rowMap(linksTS as TSPayload | null, localIdx(linksTS as TSPayload | null))
    const byLink = new Map<string, {
      p0: number; loadingPct: number; pNom: number
      carrier: string; bus0: string; bus1: string
    }>()
    if (linkMap) {
      for (const lk of links as LinkT[]) {
        const p0 = linkMap.get(lk.name)
        if (p0 == null) continue
        const pNomOpt = lk.p_nom_opt
        const pNom = (pNomOpt && Number.isFinite(pNomOpt) && pNomOpt > 0)
          ? pNomOpt
          : (lk.p_nom ?? 0)
        const loadingPct = pNom > 0 ? Math.abs(p0) / pNom * 100 : 0
        byLink.set(lk.name, {
          p0, loadingPct, pNom,
          carrier: lk.carrier ?? '',
          bus0: lk.bus0, bus1: lk.bus1,
        })
      }
    }

    // ── Per-(bus, category) effective capacity at this snapshot's period ──
    // Walks vintage_results to compute the effective p_nom per asset for the
    // snapshot's investment period. Falls back to the asset's static p_nom
    // (or p_nom_opt when no vintage results exist) so single-period and
    // non-extendable assets still report the right number.
    //
    // Period for THIS snapshot — read directly from the multi-period
    // payload's `periods` array (mirrors the MultiIndex's level-0). For
    // flat / single-period payloads `periods` is undefined → null
    // (effectiveCapForAsset then sums every vintage as if all are active).
    // Include `lkts` in the fallback chain so a link-only network (no
    // generator / load / line dispatch but plenty of link flows — H2-only
    // sub-networks for instance) still resolves its investment-period axis.
    // QA-flagged at V1/V2 review.
    const tsAny = (ts ?? lts ?? lints ?? lkts) as TSPayload | null
    // `tsAny.periods` is parallel to `tsAny.index`/`tsAny.data` — chunk-local
    // like everything else on this payload — so it needs the same
    // global→local offset as `gMap`/`lMap`/etc., not the raw global `idx`.
    const tsAnyLocalIdx = localIdx(tsAny)
    // `tsAny.periods` is `Array<number | string>` on the canonical TSPayload
    // (a multi-period payload can in principle carry string period labels —
    // see shared.tsx), but PyPSA's own convention is year-as-int, and
    // `ts_payload` always emits ints when it can parse them. Cast rather
    // than re-litigate the union here.
    const periodFromIso = periodAt(tsAny, tsAnyLocalIdx)
    const vrAll = (study?.results ?? vintageResultsRaw?.results) as VintageResults | undefined
    // The period-effective rule lives in site3d/capacity.ts (shared with the 3D view).
    const effectiveCapForAsset = (cls: string, name: string, fallback: number): number =>
      periodEffectiveCap(vrAll, cls, name, periodFromIso, fallback)

    const byAssetGroupCapacity = new Map<string, number>()
    const bumpCap = (busName: string, category: string, mw: number) => {
      const k = `${busName}|${category}`
      byAssetGroupCapacity.set(k, (byAssetGroupCapacity.get(k) ?? 0) + mw)
    }
    for (const g of generators as Generator[]) {
      const fallback = (g.p_nom_opt
        ?? g.p_nom ?? 0)
      const cap = effectiveCapForAsset('Generator', g.name, fallback)
      bumpCap(g.bus, isRenewableCarrier(g.carrier) ? 'Renewables' : 'Thermal', cap)
    }
    for (const s of storageUnits as StorageUnit[]) {
      const fallback = (s.p_nom_opt
        ?? s.p_nom ?? 0)
      const cap = effectiveCapForAsset('StorageUnit', s.name, fallback)
      bumpCap(s.bus, 'Storage', cap)
    }
    for (const s of stores as Store[]) {
      const fallback = (s.e_nom_opt
        ?? s.e_nom ?? 0)
      const cap = effectiveCapForAsset('Store', s.name, fallback)
      bumpCap(s.bus, 'Storage', cap)
    }
    // Loads have no capacity expansion — skip.

    // ── Per component (A2's asset nodes) — the same rows, one entry each ──
    const byAsset = new Map<string, AssetOverlay>()
    const soc = (energy: number | undefined, cap: number): number | null =>
      energy != null && Number.isFinite(energy) && cap > 0 ? (energy / cap) * 100 : null
    for (const g of generators as Generator[]) {
      byAsset.set(`Generator:${g.name}`, {
        cls: 'Generator', dispatchMW: gMap?.get(g.name) ?? null, socPct: null,
        capacity: effectiveCapForAsset('Generator', g.name, g.p_nom_opt ?? g.p_nom ?? 0),
      })
    }
    for (const ld of loads as Load[]) {
      byAsset.set(`Load:${ld.name}`, { cls: 'Load', dispatchMW: lMap?.get(ld.name) ?? null, socPct: null, capacity: null })
    }
    for (const s of storageUnits as StorageUnit[]) {
      const pNom = effectiveCapForAsset('StorageUnit', s.name, s.p_nom_opt ?? s.p_nom ?? 0)
      byAsset.set(`StorageUnit:${s.name}`, {
        cls: 'StorageUnit', dispatchMW: sdMap?.get(s.name) ?? null,
        socPct: soc(socMap?.get(s.name), (s.max_hours ?? 0) * pNom), capacity: pNom,
      })
    }
    for (const s of stores as Store[]) {
      const eNom = effectiveCapForAsset('Store', s.name, s.e_nom_opt ?? s.e_nom ?? 0)
      byAsset.set(`Store:${s.name}`, {
        cls: 'Store', dispatchMW: stMap?.get(s.name) ?? null, socPct: soc(eMap?.get(s.name), eNom), capacity: eNom,
      })
    }
    for (const lk of links as LinkT[]) {
      byAsset.set(`Link:${lk.name}`, {
        cls: 'Link', dispatchMW: linkMap?.get(lk.name) ?? null, socPct: null,
        capacity: effectiveCapForAsset('Link', lk.name, lk.p_nom_opt ?? lk.p_nom ?? 0),
      })
    }

    return {
      enabled: true,
      idx, iso,
      kind: flowOverlayKind,
      byBus, byLine, byLink, byTransformer, byAssetGroup, byAssetGroupSoC,
      byAssetGroupCapacity, byAsset,
    }
  }, [
    enableQueries, resultsSnapshotIdx, gensTS, loadTS, linesTS, linksTS, trsTS, linesReactiveTS,
    storageDispatchTS, storeDispatchTS, storageSoCTS, storeEnergyTS,
    generatorsRead, loads, linesRead, linksRead, transformersRead, storageUnitsRead, storesRead, study, studySizes, flowOverlayKind,
    vintageResultsRaw,
  ])

  return (
    <CanvasResultsContext.Provider value={value}>
      {children}
    </CanvasResultsContext.Provider>
  )
}

// Helper for consumers — pretty-print MW in either MW or kW depending on size.
export function fmtMW(mw: number, digits = 1): string {
  const a = Math.abs(mw)
  if (a < 1) return `${(mw * 1000).toFixed(0)} kW`
  if (a >= 1000) return `${(mw / 1000).toFixed(digits)} GW`
  return `${mw.toFixed(digits)} MW`
}

// Colour bands for results, on index.css tokens (expert-catalogue 04, spec
// §5.1). Each reads the resolved value, so three.js and Leaflet can use it too;
// it is `var(--token)` where no stylesheet is loaded (tests).
const band = (token: string): string => readToken(token, cssVar(token))

// Color band for line loading: green/amber/red. One table for the colour and
// the legend key (components/LoadingKey.tsx), highest band first.
export const LOADING_BANDS: readonly { min: number; color: string; label: string }[] = [
  { min: 90, get color() { return band('--color-band-high') }, label: '90 % and over' },
  { min: 50, get color() { return band('--color-band-mid') }, label: '50–90 %' },
  { min: -Infinity, get color() { return band('--color-band-low') }, label: 'Under 50 %' },
]
// Stroke for a branch with no result in the time step while the overlay is on.
export const NO_RESULT_TOKEN = '--color-band-none'
export const noResultColor = () => band(NO_RESULT_TOKEN)
export function loadingColor(pct: number): string {
  return (LOADING_BANDS.find(b => pct >= b.min) ?? LOADING_BANDS[LOADING_BANDS.length - 1]).color
}

// Color band for storage state of charge (%): red below 20, amber below 80,
// green above — the BESS health bands the schematic's storage cards use.
export function socColor(pct: number): string {
  if (pct < 20) return band('--color-band-high')
  if (pct < 80) return band('--color-band-mid')
  return band('--color-band-low')
}
