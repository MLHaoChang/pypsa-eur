// 3D site view.
//
// Phase 1 (docs/superpowers/specs/2026-09-29-3d-site-view-phase1-design.md):
// a SITE — a user-drawn boundary grouping one or more buses — opened as a
// portal from the map. One switchyard per member bus at that bus's offset
// from the site origin; every component attached to a member bus is drawn
// as parametric boxes packed around its yard, or at its placement if the
// user moved it; the boundary is a ribbon on the ground; the status line
// says whether the plan fits the plot (D9); the selected object carries a
// gizmo (D7).
//
// Clicking a box selects the component exactly as the other two canvases do
// (`setSelectedComponent({type, name})`), so the properties panel opens and
// an edit there re-generates the geometry through the normal query
// invalidation — the scene holds no state of its own beyond hover and camera.
//
// Frames. Everything in the scene is metres east/north of the SITE ORIGIN
// (the boundary's stored centroid); the layout is built in that frame.
//
// Distances (S3, owner decision O1). Every member branch's site distance —
// along its map route, else Manhattan × the routing factor — is computed
// once per layout (`site3d/siteDistances.ts`), shown on its hover label and
// in the results readout, and its flow chevrons run along the route. With
// the project's "Derive lengths from geometry" on, a placement change that
// moves either end of a branch writes a straight two-point `site` route
// into the map document (never over a route the user drew) and queues the
// branch's length to follow once that PUT has landed, exactly as a route
// edit on the map does; the rescale previews reach the same dialog host.
//
// This module is loaded lazily (App.tsx) and is the only importer of three.js
// (and of the site3d modules that import it).

import { useThemeTick } from '../utils/useThemeTick'
import React, { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Canvas, useFrame, useThree, type ThreeEvent } from '@react-three/fiber'
import { OrbitControls, Line, PivotControls } from '@react-three/drei'
import * as THREE from 'three'
import { useUIStore } from '../store/uiStore'
import { nk } from '../utils/queryKeys'
import { networkApi } from '../api/network'
import { projectsApi } from '../api/projects'
import { busLatLng } from '../utils/geo'
import { tileRangeAround, mosaicExtent, zoomFor, tileCount, fromLocal, type LngLat, type LocalExtent } from '../site3d/geo'
import { buildGroundMosaic, ESRI_ATTRIBUTION } from '../site3d/imagery'
import { sitesApi, contextErrorMessage, contextFailureBacksOff } from '../api/sites'
import { CONTEXT_UNREACHABLE_COPY, contextFailureToast } from '../api/siteScene'
import axios from 'axios'
import toast from 'react-hot-toast'
import {
  buildingsGeometry, linesToRibbons, areasGeometry, heightmapToDisplacement, terrainSampler, groundHeightAt,
  groundMode, hillshadeCanvas, terrainCellMetres, RIBBON_COLOR, AREA_COLOR, BUILDING_COLOR, OSM_ATTRIBUTION, type HeightAt,
} from '../site3d/context'
import { buildSiteLayout, objectKey, type SiteObject } from '../site3d/layout'
import { hiddenKeys, periodYears } from '../site3d/periods'
import { objectGeometry, type ObjectGeometry } from '../site3d/objectGeometry'
import { emissiveFor, PICKED_COLOR } from '../site3d/resultStyle'
import { HERO_MODELS } from '../site3d/heroes'
import { HeroInstances, preloadHeroes, useHero } from '../site3d/heroLoader'
import SceneErrorBoundary from '../site3d/SceneErrorBoundary'
import { DEFAULT_LIBRARY, legendFor, withPlaceholderNote } from '../site3d/assetLibrary'
import { clickPicks } from '../site3d/groupEdit'
import { matrixFor, placementFromMatrix } from '../site3d/placementMath'
import { screenToGround, groundToScreen } from '../site3d/raycast'
import { registerSiteDropTarget, unregisterSiteDropTarget } from '../site3d/dropRegistry'
import SiteOverlay from '../components/SiteOverlay'
import NativeBuildings from '../site3d/NativeBuildings'
import SiteScenePanel from '../site3d/SiteScenePanel'
import { useSceneExport } from '../site3d/sceneExport'
import { useModelProposal, useSceneProposal, useSiteScene } from '../site3d/useSiteScene'
import { emptyLayoutFor, sceneOsmIds } from '../site3d/nativeSite'
import AssetFootprintEditor from '../components/AssetFootprintEditor'
import { useDispatchFresh, useSolveSettled } from '../site3d/useDispatchFresh'
import { useReducedMotion, flyStart, flyPose, flyDuration, type Pose } from '../site3d/motion'
import { useSiteResults, type SiteComponents, type SiteResultObject } from '../site3d/useSiteResults'
import { ResultsLayer, ObjectRegistryContext, useRegisterObject, type EasedVisual, type ObjectRegistry } from '../site3d/resultsLayer'
import { createResultsStore, type ResultsStore } from '../site3d/resultsStore'
import { siteVisuals, type Visual } from '../site3d/resultStyle'
import SiteLegend from '../components/SiteLegend'
import SiteResultsReadout from '../components/SiteResultsReadout'
import SceneResultsPanel from '../site3d/SceneResultsPanel'
import LoadPfShort from './results/LoadPfShort'
import { effectiveSizing } from '../site3d/sizing'
import { toScene, fitCamera, shiftPose, chooseSite, unionBounds, halfSizeFor, type Bounds } from '../site3d/scene'
import { useSitesStore } from '../site3d/sitesStore'
import { writeActiveSite } from '../site3d/activeSite'
import { boundaryToLocal } from '../site3d/boundary'
import { busOffsets, siteBounds } from '../site3d/siteModel'
import { awayUnits, fitReport, type FitObject } from '../site3d/fit'
import { placementFindings, findingKeys, nativeFindings, nativeFindingKeys } from '../site3d/placementCheck'
import { sceneObstacles, withSceneRoofs } from '../site3d/associations'
import { libraryGaps, libraryGapLine } from '../site3d/libraryGaps'
import { thumbSize, captureDue } from '../site3d/thumbnail'
import WalkControls from '../site3d/WalkControls'
import { useThumbnailStore } from '../site3d/thumbnailStore'
import { usePlacementFindings } from '../site3d/placementFindingsStore'
import SiteLayoutFindings from '../components/SiteLayoutFindings'
import ExampleSiteNotice from '../components/ExampleSiteNotice'
import SiteEmptyNotice, { useSiteFill } from '../components/SiteEmptyNotice'
import SiteEmptyState from '../components/SiteEmptyState'
import CanvasEmptyState from '../components/CanvasEmptyState'
import CanvasLensChip from '../components/CanvasLensChip'
import { useCanvasMarks, type MarkedAsset } from '../canvas/CanvasStates'
import { LENS_DIM_OPACITY } from '../canvas/assetStates'
import { AssumedBadge, AssumedDot, NeedsBadge, NeedsTriangle } from '../canvas/StateMarks'
import type { Bus, ProjectInfo } from '../api/types'
import type { Site, SiteContext } from '../site3d/types'
import { queueLengthFromGeometry, setLengthsDerivedSink, useMapLayoutLifecycle, useMapLayoutStore } from './mapLayoutStore'
import {
  affectedBranches, distanceLabel, distanceTitle, edgeKeyOf, flowAnchorsAlong, siteDistances, siteRoutePoints, yardsOf,
  type SiteDistance, type XY,
} from '../site3d/siteDistances'
import { applyLengthsDerived } from '../utils/lengthsDerived'
import { colourOf } from '../utils/cssTokens'

/** The one empty list the component queries fall back to (stable identity). */
const NONE: never[] = []

/** The hero models' credit (CC0 needs none; the spec gives it anyway, §5.1). */
const MODELS_ATTRIBUTION = 'Models: Kenney (CC0)'

/**
 * What an object's geometry is made of, as a string: the layout returns new
 * `parts` / `anchors` arrays on every build, so identity says nothing; the
 * content decides whether the merged geometry (and the memoised mesh) must
 * change. Cached per object instance.
 */
const signatures = new WeakMap<SiteObject, string>()
function geometrySignature(o: SiteObject): string {
  let sig = signatures.get(o)
  if (sig === undefined) { sig = JSON.stringify([o.parts, o.color, o.anchors]); signatures.set(o, sig) }
  return sig
}

// ── One object = one merged mesh (plus a rotor per turbine), one click target ─

/**
 * One site object: its merged body (every part except the rotor blades, one
 * vertex-coloured mesh — Phase 2 E5) and one rotor group per turbine, pivoted
 * at its hub so the results layer can spin it. Selection, hover and the
 * outside-the-boundary warning glow through the emissive channel only
 * (`emissiveFor`); vertex colours keep each part's own colour.
 */
/** The picked outline: the footprint plus a 0.6 m margin, just above the ground (scene frame: z = −north). */
function pickedOutline([w, d]: [number, number]): [number, number, number][] {
  const x = w / 2 + 0.6, z = d / 2 + 0.6, y = 0.1
  return [[-x, y, -z], [x, y, -z], [x, y, z], [-x, y, z], [-x, y, -z]]
}

const SiteObjectMesh = React.memo(function SiteObjectMesh({ obj, selected, hovered, outside, warn, picked = false, dimmed = false, pivot, flowPath = null, onHover, onSelect }: {
  obj: SiteObject
  /** The function lens ignores this type: drawn at LENS_DIM_OPACITY, still clickable (canvas/assetStates). */
  dimmed?: boolean
  /** A branch's map route in site metres (S3): its flow chevrons run along it instead of its own anchor. */
  flowPath?: XY[] | null
  selected: boolean
  hovered: boolean
  /** The red outline: sticks out of the site boundary (fit check, D9) or stands inside a keep-out (S2). */
  outside: boolean
  /** The amber outline: any other layout finding (S2). */
  warn: boolean
  /** SC-02d: picked for group editing or detach — a ground outline in its own colour. */
  picked?: boolean
  /** Wrapped in a PivotControls whose matrix carries position and heading — render at identity. */
  pivot?: boolean
  /** Called with the object's key (`Class:name`) on pointer-over, null on pointer-out. */
  onHover: (key: string | null) => void
  /** `shift`: the click held Shift (SC-02d: toggles the pick of a placed item). */
  onSelect: (obj: SiteObject, shift: boolean) => void
}) {
  countRender(`mesh:${obj.type}:${obj.name}`)
  const [ox, oy] = pivot ? [0, 0] : obj.origin
  const heading = pivot ? 0 : obj.heading
  const sig = geometrySignature(obj)
  const heroId = DEFAULT_LIBRARY.find(t => t.id === obj.kind)?.hero
  const model = heroId ? HERO_MODELS[heroId] : null
  const hero = useHero(model)
  /* eslint-disable react-hooks/exhaustive-deps */
  const parts = useMemo(() => obj.parts, [sig])
  // Everything parametric (no hero, or while the hero loads / if it fails) …
  const all = useMemo(() => objectGeometry(obj.parts, obj.color, obj.anchors), [sig])
  // … and what stays parametric beside a hero (skids, stacks, BoP).
  const rest = useMemo(() => (model ? objectGeometry(obj.parts, obj.color, obj.anchors, q => !q.heroable) : null), [sig, model])
  /* eslint-enable react-hooks/exhaustive-deps */
  useEffect(() => () => { all.body?.dispose(); for (const r of all.rotors) r.geometry.dispose() }, [all])
  useEffect(() => () => { rest?.body?.dispose(); for (const r of rest?.rotors ?? []) r.geometry.dispose() }, [rest])
  const glow = emissiveFor({ selected, hovered, outside, warn }, obj.color)
  // The results layer drives this group per frame (gauge, glow, spin, flow).
  const groupRef = useRef<THREE.Group>(null)
  // The flow anchor along the route, in the object's frame — computed when the layout or the route changes, never per frame.
  const anchors = useMemo(() => flowAnchorsAlong(obj, flowPath),
    [obj.anchors, flowPath, obj.origin[0], obj.origin[1], obj.heading]) // eslint-disable-line react-hooks/exhaustive-deps
  const registered = useMemo(() => ({ type: obj.type, name: obj.name, kind: obj.kind, bus: obj.bus, color: obj.color, anchors }),
    [obj.type, obj.name, obj.kind, obj.bus, obj.color, anchors])
  useRegisterObject(objectKey(obj), groupRef, registered, selected || hovered || outside || warn)
  const material = (
    <meshStandardMaterial vertexColors emissive={glow.color} emissiveIntensity={glow.intensity} roughness={0.7} metalness={0.1}
      transparent={dimmed} opacity={dimmed ? LENS_DIM_OPACITY : 1} />
  )
  const parametric = (g: ObjectGeometry) => (
    <>
      {g.body && <mesh geometry={g.body} castShadow receiveShadow>{material}</mesh>}
      {g.rotors.map(r => (
        <group key={r.turbine} name={`rotor:${r.turbine}`} position={r.origin}>
          <mesh geometry={r.geometry} castShadow receiveShadow>{material}</mesh>
        </group>
      ))}
    </>
  )
  return (
    <group
      ref={groupRef}
      name={`${obj.type}:${obj.name}`}
      position={toScene(ox, oy, obj.elevation ?? 0)}
      // Heading is clockwise from north; a rotation about the up axis by −heading.
      rotation={[0, (-heading * Math.PI) / 180, 0]}
      onClick={(e: ThreeEvent<MouseEvent>) => { e.stopPropagation(); onSelect(obj, e.nativeEvent.shiftKey) }}
      onPointerOver={(e: ThreeEvent<PointerEvent>) => { e.stopPropagation(); onHover(objectKey(obj)) }}
      onPointerOut={() => onHover(null)}
    >
      {picked && (
        // A ground outline around the footprint, in the object's frame (it turns with the heading).
        <Line points={pickedOutline(obj.footprint)} color={colourOf(PICKED_COLOR)} lineWidth={2.5} />
      )}
      {model && rest && hero.status === 'ready' ? (
        // The parametric form while the model loads and if it fails (E8); the
        // boundary only guards drawing a loaded model.
        <SceneErrorBoundary fallback={parametric(all)} resetKey={model.id}>
          {parametric(rest)}
          <HeroInstances parts={parts} pieces={hero.value} model={model} tint={obj.color} glow={glow} opacity={dimmed ? LENS_DIM_OPACITY : 1} />
        </SceneErrorBoundary>
      ) : parametric(all)}
    </group>
  )
}, (a, b) =>
  a.selected === b.selected && a.hovered === b.hovered && a.outside === b.outside && a.warn === b.warn && a.picked === b.picked && a.pivot === b.pivot &&
  a.dimmed === b.dimmed &&
  a.onHover === b.onHover && a.onSelect === b.onSelect && samePath(a.flowPath, b.flowPath) &&
  // The same object if the layout rebuilt it with the same content and place.
  (a.obj === b.obj || (objectKey(a.obj) === objectKey(b.obj) && a.obj.origin[0] === b.obj.origin[0] && a.obj.origin[1] === b.obj.origin[1] &&
    a.obj.heading === b.obj.heading && a.obj.elevation === b.obj.elevation && a.obj.summary === b.obj.summary && geometrySignature(a.obj) === geometrySignature(b.obj))))

/** The same flow path (by content: the layout hands out new arrays each build). */
function samePath(a: XY[] | null | undefined, b: XY[] | null | undefined): boolean {
  if (a === b) return true
  if (!a || !b || a.length !== b.length) return false
  for (let i = 0; i < a.length; i++) if (a[i][0] !== b[i][0] || a[i][1] !== b[i][1]) return false
  return true
}

// ── Hover / selection labels: plain DOM over the canvas ──────────────────────
//
// Not drei's <Html>: that renders each label through its own React root and
// unmounts it synchronously in a layout-effect cleanup, which React warns
// about when the 3D tree tears down mid-render (Open in 3D) and which
// occasionally threw "removeChild … not a child of this node" (Phase 1 QA).
// The labels are ordinary elements in the page's own tree; this component
// only moves them, once per frame, to the projected top of their object.

function LabelTracker({ keys, refs, results, objects }: {
  keys: string[]; refs: React.MutableRefObject<Record<string, HTMLDivElement | null>>
  /** The label's last line is the object's result at this snapshot (spec §6.4). */
  results: ResultsStore; objects: readonly SiteObject[]
}) {
  const scene = useThree(s => s.scene)
  const camera = useThree(s => s.camera)
  const size = useThree(s => s.size)
  const box = useMemo(() => new THREE.Box3(), [])
  const v = useMemo(() => new THREE.Vector3(), [])
  const cache = useRef<{ r: unknown; objects: unknown; visuals: Map<string, Visual> }>({ r: null, objects: null, visuals: new Map() })
  useFrame(() => {
    const r = results.get()
    if (cache.current.r !== r || cache.current.objects !== objects) cache.current = { r, objects, visuals: siteVisuals(r.states, objects) }
    for (const key of keys) {
      const el = refs.current[key]
      if (!el) continue
      const line = el.querySelector('[data-result-line]')
      const text = cache.current.visuals.get(key)?.label ?? ''
      if (line && line.textContent !== text) line.textContent = text
      const o = scene.getObjectByName(key)
      if (!o) { el.style.visibility = 'hidden'; continue }
      box.setFromObject(o)
      box.getCenter(v)
      v.y = box.max.y + 4
      v.project(camera)
      if (v.z > 1) { el.style.visibility = 'hidden'; continue }
      el.style.visibility = 'visible'
      el.style.transform = `translate(${((v.x + 1) / 2) * size.width}px, ${((1 - v.y) / 2) * size.height}px) translate(-50%, -100%)`
    }
  })
  return null
}

// ── Ground plane: the tile mosaic, or a flat grey slab while it loads ────────
//
// The imagery is UNLIT (meshBasicMaterial): a satellite photo already has the
// sun baked in, and shading it again darkens it and doubles the shadows. The
// objects' shadows still land on it through a second, transparent
// ShadowMaterial plane a hair above — three.js's standard shadow-catcher.

/** A sharper photo around the plot, laid over the ground: equipment far outside
 *  the fence widens the ground mosaic until its tiles blur the plot itself. */
function PlotDetail({ origin, halfSizeM, terrain, baseHeight, onMiss }: {
  origin: LngLat
  halfSizeM: number
  terrain: Parameters<typeof heightmapToDisplacement>[0] | null
  baseHeight: number
  onMiss: () => void
}) {
  const patch = useMemo(() => {
    const range = tileRangeAround(origin, halfSizeM, zoomFor(origin.lat, halfSizeM))
    return { range, extent: mosaicExtent(origin, range) }
  }, [origin, halfSizeM])
  const [texture, setTexture] = useState<THREE.CanvasTexture | null>(null)
  useEffect(() => {
    let cancelled = false
    setTexture(null)
    buildGroundMosaic(patch.range).then(({ canvas, missing }) => {
      // A patch with holes would cover good ground with grey: keep the ground instead.
      if (cancelled || missing) return
      const t = new THREE.CanvasTexture(canvas)
      t.colorSpace = THREE.SRGBColorSpace
      t.anisotropy = 8
      setTexture(t)
    }).catch(() => { /* the ground mosaic underneath stays */ })
    return () => { cancelled = true }
  }, [patch])
  useEffect(() => () => { texture?.dispose() }, [texture])
  const geometry = useMemo(() => (terrain ? heightmapToDisplacement(terrain, origin, patch.extent, baseHeight) : null), [terrain, origin, patch, baseHeight])
  useEffect(() => () => { geometry?.dispose() }, [geometry])
  if (!texture) return null
  return (
    <group position={[0, 0.05, 0]}>
      <Ground extent={patch.extent} texture={texture} textureKind="imagery" geometry={geometry} onMiss={onMiss} />
    </group>
  )
}

/** The layout's `away` input: the example's far wind and solar, and where its plot ends to the north. */
function awayOf(site: Site) {
  return { units: awayUnits(site), plotNorth: siteBounds(site).y1 }
}

function Ground({ extent, texture, textureKind, geometry, onMiss }: {
  extent: LocalExtent
  texture: THREE.Texture | null
  /** Part of the material key: a hillshade and a photo must never share a compiled material. */
  textureKind: 'imagery' | 'hillshade'
  /** The terrain-displaced ground (WP5); a flat plane over `extent` when null. */
  geometry: THREE.BufferGeometry | null
  onMiss: () => void
}) {
  const w = extent.east - extent.west
  const d = extent.north - extent.south
  const cx = (extent.east + extent.west) / 2
  const cy = (extent.north + extent.south) / 2
  const flat: [number, number, number] = [-Math.PI / 2, 0, 0]
  /* Keyed so the textured material is a NEW material, not the grey one with
     `map` patched in: a material compiled without a map keeps its mapless
     program when `map` is assigned later, and under some drivers that
     renders black rather than white. */
  const material = texture
    ? <meshBasicMaterial key={textureKind} map={texture} toneMapped={false} />
    : <meshBasicMaterial key="flat" color={colourOf('--color-scene-ground')} />
  if (geometry) {
    // Already in the scene frame (heights relative to the site origin); the
    // shadow catcher is the same surface a hair above, so shadows follow
    // the slope instead of floating over a hollow.
    return (
      <group>
        <mesh geometry={geometry} position={[0, -0.05, 0]} onClick={onMiss}>{material}</mesh>
        <mesh geometry={geometry} receiveShadow>
          <shadowMaterial transparent opacity={0.35} />
        </mesh>
      </group>
    )
  }
  return (
    <group>
      <mesh position={toScene(cx, cy, -0.05)} rotation={flat} onClick={onMiss}>
        <planeGeometry args={[w, d]} />
        {material}
      </mesh>
      <mesh position={toScene(cx, cy, 0)} rotation={flat} receiveShadow>
        <planeGeometry args={[w, d]} />
        <shadowMaterial transparent opacity={0.35} />
      </mesh>
    </group>
  )
}

// ── Site context: OSM footprints, lines and areas on the terrain (WP5) ───────
//
// Static scenery: no pointer handlers, so r3f never raycasts it and a click
// on a building counts as a miss (deselect), exactly like the ground.

function ContextScenery({ context, origin, heightAt }: { context: SiteContext; origin: LngLat; heightAt: HeightAt }) {
  // Drape to the terrain's cell size; with no terrain the ground is flat and nothing needs densifying.
  const cell = context.terrain ? terrainCellMetres(context.terrain) : Infinity
  const buildings = useMemo(() => buildingsGeometry(context.buildings, origin, heightAt), [context, origin, heightAt])
  const ribbons = useMemo(() => linesToRibbons(context.lines, origin, heightAt, cell), [context, origin, heightAt, cell])
  const areas = useMemo(() => areasGeometry(context.areas, origin, heightAt, cell), [context, origin, heightAt, cell])
  useEffect(() => () => {
    buildings.dispose()
    ribbons.forEach(r => r.geometry.dispose())
    areas.forEach(a => a.geometry.dispose())
  }, [buildings, ribbons, areas])
  return (
    <group name="site-context">
      {areas.map(a => (
        <mesh key={`area:${a.kind}`} geometry={a.geometry}>
          <meshStandardMaterial color={colourOf(AREA_COLOR[a.kind])} roughness={a.kind === 'water' ? 0.35 : 0.9} metalness={0} />
        </mesh>
      ))}
      {ribbons.map(r => (
        <mesh key={`line:${r.kind}`} geometry={r.geometry} receiveShadow>
          <meshStandardMaterial color={colourOf(RIBBON_COLOR[r.kind])} roughness={1} metalness={0} />
        </mesh>
      ))}
      {buildings.getAttribute('position')?.count > 0 && (
        <mesh geometry={buildings} castShadow receiveShadow>
          <meshStandardMaterial color={colourOf(BUILDING_COLOR)} roughness={0.9} metalness={0} />
        </mesh>
      )}
    </group>
  )
}

/** An upstream failure is not retried for this long: a rate-limited Overpass must not be hit on every view switch. Refresh bypasses it. */
const CONTEXT_RETRY_MS = 5 * 60_000
const contextFailures = new Map<string, { at: number; message: string }>()

/** One line for the status strip: what the context holds. */
function contextSummary(c: SiteContext): string {
  const parts = [`${c.buildings.length} building${c.buildings.length === 1 ? '' : 's'}`, `${c.lines.length} line${c.lines.length === 1 ? '' : 's'}`]
  if (c.terrain) parts.push(c.terrain.missing_tiles ? `terrain (${c.terrain.missing_tiles} tile${c.terrain.missing_tiles === 1 ? '' : 's'} missing)` : 'terrain')
  return parts.join(' · ')
}

// ── Boundary ribbon on the ground ────────────────────────────────────────────

function BoundaryRibbon({ site, heightAt }: { site: Site; heightAt: HeightAt }) {
  const points = useMemo(() => {
    const pts = boundaryToLocal(site.boundary, site.origin).map(p => toScene(p.x, p.y, heightAt(p.x, p.y) + 0.4))
    return [...pts, pts[0]]
  }, [site, heightAt])
  return <Line points={points} color={colourOf('--color-scene-boundary')} lineWidth={2} />
}

// ── Camera: fit the plot once per mount (the Canvas is keyed on the site) ────
//
// The first fit FLIES IN (plan 3 S4; Phase 1 decision 3): from straight above
// the plot, as the map showed it, down to the fitted view over FLY_IN_MS —
// a jump cut under reduced motion. Generate 3D site, Open in 3D and the site
// picker all mount a fresh Canvas, so each of them flies; a parameter edit
// does not remount and does not. When the controls are swapped later (walk
// mode on and off) the camera stays where it is and only the orbit target
// is re-derived from where it looks.

type Controls = { target: THREE.Vector3; update: () => void; enabled: boolean }

function FitCamera({ bounds }: { bounds: Bounds }) {
  const camera = useThree(s => s.camera)
  const controls = useThree(s => s.controls) as Controls | null
  const size = useThree(s => s.size)
  const reduced = useReducedMotion()
  const fitted = useRef(false)
  const flight = useRef<{ from: Pose; to: Pose; start: number } | null>(null)
  const apply = (p: Pose) => {
    camera.position.set(...p.position)
    camera.lookAt(...p.target)
    if (controls) { controls.target.set(...p.target); controls.update() }
  }
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(() => {
    const cam = camera as THREE.PerspectiveCamera
    // The text cards stand over the left of the view: frame the plot beside them.
    const cards = Math.min(420, size.width * 0.4)
    const fit = shiftPose(fitCamera(bounds, (size.width - cards) / Math.max(size.height, 1), cam.fov), cards, size.height, cam.fov)
    if (fitted.current) {
      // Controls (re)mounted under a camera that already stands somewhere:
      // aim the orbit at the ground point in view, else at the plot centre.
      if (controls && !flight.current) {
        const dir = cam.getWorldDirection(new THREE.Vector3())
        if (dir.y < -1e-3) {
          const t = -cam.position.y / dir.y
          controls.target.copy(cam.position).addScaledVector(dir, t)
        } else controls.target.set(...fit.target)
        controls.update()
      }
      return
    }
    fitted.current = true
    cam.far = fit.far
    cam.updateProjectionMatrix()
    const to: Pose = { position: fit.position, target: fit.target }
    if (flyDuration(reduced) > 0) {
      const from = flyStart(to)
      apply(from)
      flight.current = { from, to, start: performance.now() }
    } else apply(to)
  }, [controls])
  useFrame(() => {
    const f = flight.current
    if (!f) return
    const { pose, done } = flyPose(f.from, f.to, performance.now() - f.start, flyDuration(reduced))
    if (controls) controls.enabled = false
    apply(pose)
    if (done) {
      flight.current = null
      if (controls) controls.enabled = true
    }
  })
  return null
}

// ── Debug hook (permanent, gated) — how a browser test drives this view ──────
//
// `page.screenshot` blanks large textured planes under SwiftShader (spike
// note), so a test reads the canvas through `snapshot()`; and it needs each
// object's screen position to click it. Only in dev builds, or when the URL
// carries `site3dDebug`.

const DEBUG_ENABLED = import.meta.env.DEV || (typeof location !== 'undefined' && location.search.includes('site3dDebug'))

/**
 * Render counters for the debug hook (Phase 2 plan Tasks 0.4, 2.2, 6.2): how
 * often each component has rendered, so a browser test can show that a
 * snapshot step re-renders only the results driver. Counted only when the
 * hook is enabled. They count render CALLS, not commits (StrictMode doubles
 * them in a dev build) and are never reset: compare deltas across an action,
 * never absolute values.
 */
const renderCounts: Record<string, number> = {}
function countRender(name: string): void {
  if (DEBUG_ENABLED) renderCounts[name] = (renderCounts[name] ?? 0) + 1
}

function Site3dDebugHook({ objects, site, context, groundMode: mode, heightAt, results, eased }: { objects: SiteObject[]; site: Site; context: SiteContext | null; groundMode: string; heightAt: HeightAt; results: ResultsStore; eased: React.MutableRefObject<Map<string, EasedVisual>> }) {
  const camera = useThree(s => s.camera)
  const scene = useThree(s => s.scene)
  const gl = useThree(s => s.gl)
  const size = useThree(s => s.size)
  useEffect(() => {
    // From the object's DATA, not its meshes: the centre of its first part
    // (the main body by convention — a genset block's 20 m stack or a wind
    // object's empty sky between turbines would put a bounding-box centre in
    // mid-air), through the object's origin, heading and terrain lift. After
    // Phase 2 merges an object's parts into one mesh, or replaces them with a
    // hero model, the meshes no longer say where the body is.
    const project = (key: string) => {
      const obj = objects.find(o => objectKey(o) === key)
      const first = obj?.parts[0]
      if (!obj || !first) return null
      const local = new THREE.Vector3(...toScene(first.pos[0], first.pos[1], first.pos[2]))
        .applyAxisAngle(new THREE.Vector3(0, 1, 0), (-obj.heading * Math.PI) / 180)
      const world = local.add(new THREE.Vector3(...toScene(obj.origin[0], obj.origin[1], heightAt(obj.origin[0], obj.origin[1]) + (obj.elevation ?? 0))))
      camera.updateMatrixWorld()
      const v = world.project(camera)
      const rect = gl.domElement.getBoundingClientRect()
      return { x: rect.left + ((v.x + 1) / 2) * rect.width, y: rect.top + ((1 - v.y) / 2) * rect.height }
    }
    const hook = {
      project,
      objects: objects.map(o => ({ key: `${o.type}:${o.name}`, kind: o.kind, origin: o.origin, heading: o.heading, parts: o.parts.length, summary: o.summary })),
      /** Draw calls of the last frame (the shadow pass counts too). */
      calls: () => gl.info.render.calls,
      /** Instanced hero meshes in the scene (0 while loading or after a failed load). */
      heroMeshes: () => { let n = 0; scene.traverse(o => { if (o.name === 'hero' || o.name === 'hero-rotor') n++ }); return n },
      renders: () => ({ ...renderCounts }),
      /** The results map the driver last wrote (spec §6.1): snapshot, timestamp, per-object state. */
      results: () => { const r = results.get(); return { idx: r.idx, iso: r.iso, states: Object.fromEntries(r.states) } },
      /** What the results layer showed on the last frame for one object: gauge, spin, glow, flow, loading. */
      visual: (key: string) => { const v = eased.current.get(key); return v ? { ...v } : null },
      /** The emissive the object's materials carry now (the first glowable one; decorations excluded). */
      glow: (key: string) => {
        let out: { color: string; intensity: number } | null = null
        scene.getObjectByName(key)?.traverse(o => {
          const m = (o as THREE.Mesh).material as THREE.MeshStandardMaterial | undefined
          if (!out && !o.userData.site3dDecor && m?.isMeshStandardMaterial) out = { color: `#${m.emissive.getHexString()}`, intensity: +m.emissiveIntensity.toFixed(3) }
        })
        return out
      },
      site: { id: site.id, name: site.name, placements: site.placements },
      context: context ? { buildings: context.buildings.length, lines: context.lines.length, areas: context.areas.length, terrain: !!context.terrain, missingTiles: context.terrain?.missing_tiles ?? null } : null,
      groundMode: mode,
      snapshot: () => { gl.render(scene, camera); return gl.domElement.toDataURL('image/png') },
    }
    ;(window as unknown as { __site3d?: unknown }).__site3d = hook
    return () => { delete (window as unknown as { __site3d?: unknown }).__site3d }
  }, [camera, scene, gl, size, objects, site, context, mode, heightAt, results, eased])
  return null
}

// ── Results driver (spec §6.1) ───────────────────────────────────────────────

/**
 * The only component that renders per snapshot: it reads the timeline and
 * the Eye from the store and writes the snapshot's results map into the
 * results store, which the scene reads per frame and the readout, legend
 * and labels subscribe to — SiteCanvas and the meshes never re-render for a
 * snapshot step.
 */
const SiteResultsDriver = React.memo(function SiteResultsDriver({ out, project, current, freshSince, objects, components }: {
  out: ResultsStore; project: string | null; current: boolean; freshSince: number
  objects: readonly SiteResultObject[]; components: SiteComponents
}) {
  countRender('results-driver')
  const enabled = useUIStore(s => s.resultsOverlayEnabled)
  const idx = useUIStore(s => s.resultsSnapshotIdx)
  const source = useUIStore(s => s.resultSource)
  const results = useSiteResults({ project, enabled, current, freshSince, idx, source, objects, components })
  useLayoutEffect(() => { out.set(results) }, [out, results])
  return null
})

// ── Drop target: offer the ground plane to the palette drag (D16) ────────────

function DropTargetRegistrar({ siteId }: { siteId: string }) {
  const camera = useThree(s => s.camera)
  const gl = useThree(s => s.gl)
  useEffect(() => {
    const target = {
      siteId,
      screenToGround: (cx: number, cy: number) => screenToGround(camera, gl.domElement.getBoundingClientRect(), cx, cy),
      groundToScreen: (x: number, y: number) => groundToScreen(camera, gl.domElement.getBoundingClientRect(), x, y),
    }
    registerSiteDropTarget(target)
    return () => unregisterSiteDropTarget(target)
  }, [siteId, camera, gl])
  return null
}

// ── Thumbnail capture (plan 3 S5): the site from the south, on request ───────
//
// A bump of `nonce` captures on the next frame: the scene is rendered once
// through a camera at the fitted south view (the user's orbit is untouched),
// read straight off the WebGL canvas — `toDataURL` / `drawImage` right after
// `gl.render` in the same task is what the spike found reliable, where
// `page.screenshot` lies — scaled to THUMB_MAX_PX and handed over as a PNG
// blob. The loop's own render follows in the same frame, so nothing of the
// capture view is ever shown.

function ThumbnailCapture({ nonce, bounds, onPng }: { nonce: number; bounds: Bounds; onPng: (png: Blob) => void }) {
  const gl = useThree(s => s.gl)
  const scene = useThree(s => s.scene)
  const camera = useThree(s => s.camera)
  const size = useThree(s => s.size)
  const pending = useRef(0)
  useEffect(() => { if (nonce > 0) pending.current = nonce }, [nonce])
  useFrame(() => {
    if (!pending.current) return
    pending.current = 0
    const cam = (camera as THREE.PerspectiveCamera).clone()
    const fit = fitCamera(bounds, size.width / Math.max(size.height, 1), cam.fov)
    cam.position.set(...fit.position)
    cam.far = fit.far
    cam.updateProjectionMatrix()
    cam.lookAt(...fit.target)
    gl.render(scene, cam)
    const src = gl.domElement
    const { w, h } = thumbSize(src.width, src.height)
    if (!w || !h || typeof document === 'undefined') return
    const out = document.createElement('canvas')
    out.width = w
    out.height = h
    const ctx = out.getContext('2d')
    if (!ctx) return
    ctx.drawImage(src, 0, 0, w, h)
    out.toBlob(blob => { if (blob) onPng(blob) }, 'image/png')
  })
  return null
}

// ── The selected object's gizmo ───────────────────────────────────────────────

function SelectedPivot({ obj, enabled, onCommit, children }: {
  obj: SiteObject
  enabled: boolean
  onCommit: (p: { x: number; y: number; heading: number }) => void
  children: React.ReactNode
}) {
  // A NEW matrix per position: drei's autoTransform writes into this object
  // during a drag; when the placement lands in the store the layout gives a
  // new origin and this memo hands the pivot a fresh, equal matrix.
  const matrix = useMemo(() => matrixFor({ x: obj.origin[0], y: obj.origin[1], heading: obj.heading }),
    [obj.origin[0], obj.origin[1], obj.heading]) // eslint-disable-line react-hooks/exhaustive-deps
  // drei's onDragEnd carries no matrix and fires on every pointer-up on a
  // handle, moved or not. The last dragged matrix is kept here, PER pivot
  // (keyed per object, so a fresh one per selection), seeded at drag start,
  // and a click that never moved commits nothing — a packed object must not
  // become "placed" by being touched.
  const last = useRef(new THREE.Matrix4())
  const moved = useRef(false)
  return (
    <PivotControls
      matrix={matrix}
      activeAxes={[true, false, true]}
      disableScaling
      enabled={enabled}
      fixed
      scale={90}
      depthTest={false}
      annotations={false}
      onDragStart={() => { last.current.copy(matrix); moved.current = false }}
      onDrag={l => { last.current.copy(l); moved.current = true }}
      onDragEnd={() => { if (moved.current) onCommit(placementFromMatrix(last.current)) }}
    >
      {children}
    </PivotControls>
  )
}

// ── The view ──────────────────────────────────────────────────────────────────

// Memoised: its editor-visibility prop is stable on snapshot/store changes,
// while App re-renders on every store change
// (including each snapshot step); the site must not (Phase 2 plan Task 2.2).
export default React.memo(SiteCanvas)

/** SC-07 S5b R6 (GK B V1–V2): the mounted-view marker a chat navigate into Site 3D is acknowledged by. */
const site3dAssurance = (project: string | null) =>
  ({ 'data-assurance-panel': 'map', 'data-assurance-canvas': 'site', 'data-assurance-project': project ?? '' })

function SiteCanvas({ showFootprintEditor = true }: { showFootprintEditor?: boolean }) {
  countRender('SiteCanvas')
  useEffect(() => { preloadHeroes() }, [])
  // Selectors, never the whole store: a snapshot step (resultsSnapshotIdx)
  // must not re-render the site (Phase 2 plan Task 2.2).
  const currentProject = useUIStore(s => s.currentProject)
  const selectedComponent = useUIStore(s => s.selectedComponent)
  const setSelectedComponent = useUIStore(s => s.setSelectedComponent)
  const activeSiteId = useUIStore(s => s.activeSiteId)
  const setActiveSiteId = useUIStore(s => s.setActiveSiteId)
  const sitesDoc = useSitesStore(s => s.docFor(currentProject))
  const setPlacement = useSitesStore(s => s.setPlacement)
  const removePlacement = useSitesStore(s => s.removePlacement)
  const arrangeAll = useSitesStore(s => s.arrangeAll)
  const rearrangeAll = useSitesStore(s => s.rearrangeAll)
  const readOnly = useUIStore(s => s.readOnly)

  const qBuses = useQuery({ queryKey: nk(currentProject, 'buses'), queryFn: networkApi.getBuses })
  const qGen   = useQuery({ queryKey: nk(currentProject, 'generators'),    queryFn: networkApi.getGenerators })
  const qSu    = useQuery({ queryKey: nk(currentProject, 'storage_units'), queryFn: networkApi.getStorageUnits })
  const qSt    = useQuery({ queryKey: nk(currentProject, 'stores'),        queryFn: networkApi.getStores })
  const qLoad  = useQuery({ queryKey: nk(currentProject, 'loads'),         queryFn: networkApi.getLoads })
  const qTr    = useQuery({ queryKey: nk(currentProject, 'transformers'),  queryFn: networkApi.getTransformers })
  const qLine  = useQuery({ queryKey: nk(currentProject, 'lines'),         queryFn: networkApi.getLines })
  const qLink  = useQuery({ queryKey: nk(currentProject, 'links'),         queryFn: networkApi.getLinks })
  // A stable empty list while a query loads or fails: a fresh `[]` per
  // render would rebuild the layout (and re-merge every object) each time.
  const buses = qBuses.data ?? NONE, isLoading = qBuses.isLoading
  const generators = qGen.data ?? NONE, storageUnits = qSu.data ?? NONE, stores = qSt.data ?? NONE, loads = qLoad.data ?? NONE
  const transformers = qTr.data ?? NONE, lines = qLine.data ?? NONE, links = qLink.data ?? NONE
  // Arrange rewrites the placement map from the CURRENT layout; with a
  // component list still loading (or failed) it would write a partial site.
  const allLoaded = [qBuses, qGen, qSu, qSt, qLoad, qTr, qLine, qLink].every(q => q.isSuccess)

  // uiStore restores the remembered site on every project switch; here we
  // only clear an id whose site no longer exists (deleted elsewhere), so the
  // picker and the store never disagree.
  const sitesLoaded = useSitesStore(s => !!s.loaded[currentProject ?? '__local__'])
  useEffect(() => {
    if (sitesLoaded && activeSiteId && !sitesDoc.sites.some(x => x.id === activeSiteId)) {
      setActiveSiteId(null)
      writeActiveSite(currentProject, null)
    }
  }, [sitesLoaded, activeSiteId, sitesDoc, currentProject, setActiveSiteId])

  const selectedBus = selectedComponent?.type === 'Bus' ? selectedComponent.name : null
  const site = useMemo(() => chooseSite(sitesDoc, activeSiteId, selectedBus), [sitesDoc, activeSiteId, selectedBus])
  const filling = useSiteFill(s => s.adding)
  // Export for Blender (SC-04): reads the same scene query the Site 3D panel reads.
  const sceneExport = useSceneExport(site?.id ?? null)

  // The packed layout for one bus alone, in that bus's frame — what the
  // empty state needs to size a default boundary.
  // Every network bus's carrier (not only the site's): the asset library
  // tells an electrolyser from a fuel cell by the far bus's carrier, and a
  // switchyard from an H₂/heat manifold by the bus's own.
  const busCarrier = useMemo(() => {
    const byName = new Map((buses as Bus[]).map(b => [b.name, b.carrier]))
    return (name: string) => byName.get(name)
  }, [buses])

  // Installed sizes: the default boundary it sizes is persisted, so it must
  // not follow a solve's optimum.
  const layoutForBus = (busName: string) => {
    const bus = buses.find(b => b.name === busName)
    return buildSiteLayout({ buses: [{ name: busName, v_nom: bus?.v_nom ?? 0, offset: [0, 0] }], generators, storageUnits, stores, loads, transformers, lines, links, busCarrier })
  }

  // three.js cannot read var(): each object's colour is its type token resolved
  // for the current theme (utils/assetTypes.ts), so a theme toggle rebuilds the
  // layout and the meshes take the new value with no reload (expert-catalogue 04b).
  const theme = useThemeTick()
  // Every two-port branch, for the readiness checklist (S4).
  const branches = useMemo(() => [...lines, ...links, ...transformers].map(b => ({ bus0: b.bus0, bus1: b.bus1 })), [lines, links, transformers])

  // Member buses with a position; a member that is not placed cannot be
  // drawn and is reported on the status line.
  const offsets = useMemo(() => (site ? busOffsets(site, buses as Bus[]) : {}), [site, buses])
  const memberInputs = useMemo(() => (site ? site.buses
    .filter(name => offsets[name] != null)
    .map(name => ({ name, v_nom: buses.find(b => b.name === name)?.v_nom ?? 0, offset: offsets[name] })) : []),
  [site, offsets, buses])
  const unplacedMembers = site ? site.buses.filter(name => offsets[name] == null) : []

  // Sizes: installed, or the optimum while this solve is fresh, its lists
  // are settled and unchanged, and the overlay's switch says so (spec E6) —
  // an edit (a list that refetches with new data) falls back at once.
  const { fresh: dispatchFresh, solveId } = useDispatchFresh(currentProject)
  const { current: solveCurrent, freshSince } = useSolveSettled(currentProject, solveId, [
    { key: 'buses', data: qBuses.data }, { key: 'generators', data: qGen.data }, { key: 'storage_units', data: qSu.data },
    { key: 'stores', data: qSt.data }, { key: 'loads', data: qLoad.data }, { key: 'transformers', data: qTr.data },
    { key: 'lines', data: qLine.data }, { key: 'links', data: qLink.data },
  ])
  const solved = dispatchFresh && solveCurrent
  const components = useMemo<SiteComponents>(() => ({ generators, storageUnits, stores, loads, transformers, lines, links }),
    [generators, storageUnits, stores, loads, transformers, lines, links])
  // The results driver writes the snapshot's map here; the layer reads it
  // per frame, the readout / legend / labels subscribe (spec §6.1, §6.4).
  const [resultsStore] = useState(createResultsStore)
  const [registry] = useState<ObjectRegistry>(() => new Map())
  const easedRef = useRef(new Map<string, EasedVisual>())
  const siteSizing = useUIStore(s => s.siteSizing)
  const sizing = effectiveSizing(siteSizing, solved)

  // The thumbnail (S5): once per fresh solve, and on demand (Snapshot). The
  // capture lands in `sites/<id>/thumb.png`; the hub-design card re-reads it
  // through the store's version. Quiet on failure: a picture, nothing more.
  const [captureNonce, setCaptureNonce] = useState(0)
  const capturedFor = useRef(0)
  useEffect(() => {
    if (captureDue(solved, freshSince, capturedFor.current)) {
      capturedFor.current = freshSince
      setCaptureNonce(n => n + 1)
    }
  }, [solved, freshSince])
  const bumpThumbnail = useThumbnailStore(s => s.bump)
  const siteIdForPng = site?.id ?? null
  const onPng = useCallback((png: Blob) => {
    if (!currentProject || !siteIdForPng) return
    sitesApi.putThumbnail(currentProject, siteIdForPng, png)
      .then(() => bumpThumbnail(currentProject, siteIdForPng))
      .catch(() => { /* read-only, locked or offline: no thumbnail this time */ })
  }, [currentProject, siteIdForPng, bumpThumbnail])

  // SC-01b: the native scene's buildings, and the proposal under review. The
  // context layer leaves out the OSM buildings the scene already draws.
  const sceneQuery = useSiteScene(site?.id ?? null)
  const acceptedBuildings = useMemo(() => (sceneQuery.data?.state === 'enabled' ? sceneQuery.data.buildings : []), [sceneQuery.data])
  // SC-02: those buildings are obstacles to the packer and roofs for solar items.
  const sceneBuildings = useMemo(() => sceneObstacles(acceptedBuildings), [acceptedBuildings])
  const scenePlacements = sceneQuery.data?.state === 'enabled'
    ? (sceneQuery.data.site as { placements?: Record<string, { x: number; y: number; heading: number; on?: string }> }).placements
    : undefined
  const placementsIn = useMemo(() => (site ? withSceneRoofs(site.placements, scenePlacements) : undefined), [site, scenePlacements])

  // The layout is in the SITE frame already: one yard per bus at its
  // offset, placements honoured.
  const layout = useMemo(() => (site && site.buses.length === 0
    // SC-01b: a native Site (no model equipment) is framed by its own boundary.
    ? emptyLayoutFor(site)
    : site && memberInputs.length > 0
    ? buildSiteLayout({ buses: memberInputs, generators, storageUnits, stores, loads, transformers, lines, links, placements: placementsIn, footprints: sitesDoc.asset_footprints, busCarrier, sizing, buildings: sceneBuildings, away: awayOf(site) })
    : null),
  // eslint-disable-next-line react-hooks/exhaustive-deps -- theme: re-resolve the colour tokens
  [site, placementsIn, sitesDoc.asset_footprints, memberInputs, generators, storageUnits, stores, loads, transformers, lines, links, busCarrier, sizing, sceneBuildings, theme])
  const laidOut: SiteObject[] = layout?.objects ?? []
  // The period slider hides what is built later; positions come from the full layout, so nothing moves.
  const sitePeriod = useUIStore(s => s.sitePeriod)
  const periodRows = useMemo(() => {
    const lists: Record<string, readonly object[]> = { Generator: generators, StorageUnit: storageUnits, Store: stores, Transformer: transformers, Line: lines, Link: links }
    const m = new Map<string, { build_year?: number }>()
    for (const [cls, list] of Object.entries(lists)) for (const r of list as { name: string; build_year?: number }[]) m.set(`${cls}:${r.name}`, r)
    return m
  }, [generators, storageUnits, stores, transformers, lines, links])
  const years = useMemo(() => periodYears(laidOut.map(o => periodRows.get(`${o.type}:${o.name}`)).filter((r): r is { build_year?: number } => !!r)), [laidOut, periodRows])
  const period = years.length > 1 ? (sitePeriod != null && years.includes(sitePeriod) ? sitePeriod : years[years.length - 1]) : null
  const hidden = useMemo(() => hiddenKeys(laidOut, (t, n) => periodRows.get(`${t}:${n}`), period), [laidOut, periodRows, period])
  const objects = useMemo(() => (hidden.size ? laidOut.filter(o => !hidden.has(objectKey(o))) : laidOut), [laidOut, hidden])
  // The lens and needs-input marks (canvas/CanvasStates), the same rule as the SLD and the map.
  const markedAssets = useMemo<MarkedAsset[]>(() => {
    const lists: Record<string, readonly object[]> = { Generator: generators, StorageUnit: storageUnits, Store: stores, Load: loads, Transformer: transformers, Line: lines, Link: links }
    const rows = new Map<string, Map<string, Record<string, unknown>>>()
    for (const [cls, list] of Object.entries(lists)) rows.set(cls, new Map(list.map(r => [(r as { name: string }).name, r as Record<string, unknown>])))
    return objects.filter(o => o.type !== 'Bus').map(o => ({ cls: o.type, name: o.name, typeId: o.kind, row: rows.get(o.type)?.get(o.name) ?? {} }))
  }, [objects, generators, storageUnits, stores, loads, transformers, lines, links])
  const marks = useCanvasMarks(markedAssets)

  // ── Site context (WP5): the cache first (never an upstream call), then
  // one fetch when online; a failure is shown, not retried in a loop. ──────
  const [context, setContext] = useState<SiteContext | null>(null)
  const [contextStatus, setContextStatus] = useState<string>('')
  // A failed fetch: the raw reason, shown only behind Details (UX SC-02, condition 8a).
  const [contextFailure, setContextFailure] = useState<string | null>(null)
  const [contextDetails, setContextDetails] = useState(false)
  const [contextBusy, setContextBusy] = useState(false)
  // Refresh: bump the nonce with the force flag set; the effect then skips
  // the cache and the backoff and re-POSTs (the cache is replaced only when
  // the new fetch succeeds, so a failed refresh keeps what was there).
  const [contextNonce, setContextNonce] = useState(0)
  const forceContextRef = useRef(false)
  const siteId = site?.id ?? null
  useEffect(() => {
    const force = forceContextRef.current
    forceContextRef.current = false
    if (!force) setContext(null)
    setContextFailure(null)
    setContextDetails(false)
    if (!siteId) { setContextStatus(''); return }
    if (!currentProject) { setContextStatus('site context needs a saved project'); return }
    let cancelled = false
    const key = `${currentProject}/${siteId}`
    setContextStatus(force ? 'refreshing site context…' : 'reading site context…')
    setContextBusy(true)
    ;(async () => {
      try {
        let doc = force ? null : await sitesApi.getContext(currentProject, siteId)
        if (!doc) {
          if (typeof navigator !== 'undefined' && navigator.onLine === false) {
            if (!cancelled) setContextStatus('offline: no cached site context')
            return
          }
          const failed = contextFailures.get(key)
          if (!force && failed && Date.now() - failed.at < CONTEXT_RETRY_MS) {
            if (!cancelled) { setContextStatus(''); setContextFailure(failed.message) }
            return
          }
          // Checked before the upstream call too: a StrictMode double-mount
          // or a quick site switch must not spend two Overpass calls.
          if (cancelled) return
          setContextStatus('fetching site context (OpenStreetMap + terrain)…')
          doc = await sitesApi.fetchContext(currentProject, siteId)
          contextFailures.delete(key)
        }
        if (cancelled) return
        setContext(doc)
        setContextStatus(contextSummary(doc))
      } catch (err: unknown) {
        const message = contextErrorMessage(err)
        const upstream = contextFailureBacksOff(err)
        if (upstream) contextFailures.set(key, { at: Date.now(), message })
        // The raw reason (URL, ConnectError, settings names) goes to the console and the footer's Details only.
        console.warn('Site context fetch failed:', message)
        const status = axios.isAxiosError(err) ? err.response?.status : undefined
        const words = contextFailureToast(status, upstream, message)
        if (words && !cancelled) toast.error(words, { id: 'site-context' })
        if (!cancelled) { setContextStatus(''); setContextFailure(message) }
      } finally {
        if (!cancelled) setContextBusy(false)
      }
    })()
    return () => { cancelled = true }
  }, [currentProject, siteId, contextNonce])

  // Heights relative to the site origin: the origin stays at y = 0 (the
  // packed layout, placements and the drop plane all live there) and the
  // rest of the ground rises and falls around it.
  const terrain = context?.terrain ?? null
  const siteOrigin: LngLat | null = site ? site.origin : null
  const baseHeight = useMemo(() => (terrain && siteOrigin ? groundHeightAt(terrain, siteOrigin) : 0), [terrain, siteOrigin])
  const heightAt: HeightAt = useMemo(() => (terrain && siteOrigin ? terrainSampler(terrain, siteOrigin, baseHeight) : () => 0), [terrain, siteOrigin, baseHeight])

  // Two extents. The CAMERA frames the plot (spec §6.2: fit to the boundary,
  // not to the assets — a wind farm packed outside the fence must not shrink
  // the site to a speck); the ground mosaic and the shadow frustum cover the
  // union, so an asset outside the fence still stands on imagery.
  const plotExtent: Bounds | null = useMemo(() => (site ? siteBounds(site) : null), [site])
  const siteExtent: Bounds | null = useMemo(() => {
    if (!site || !layout) return null
    return unionBounds(siteBounds(site), layout.bounds)
  }, [site, layout])
  const halfSizeM = siteExtent ? halfSizeFor(siteExtent) : 0

  const fit = useMemo(() => {
    if (!site) return null
    const fo: FitObject[] = objects.map(o => ({ key: `${o.type}:${o.name}`, origin: o.origin, footprint: o.footprint, heading: o.heading, areaM2: o.areaM2 }))
    return fitReport(fo, site)
  }, [objects, site])
  // The placement check (S2): outside the plot, overlapping, inside a
  // keep-out, short of a clearance, off its segment, turned away. Red for
  // the first and third, amber for the rest; the overlay lists them and the
  // Issues panel reads them from the store. Advisory: nothing blocks a save.
  const findings = useMemo(() => placementFindings(objects, DEFAULT_LIBRARY, { outside: fit?.outside ?? [] }), [objects, fit])
  // SC-02: a ground item inside a native building, an item off its roof or not for a roof (V17–V19).
  // Shown in the overlay, outlined here and published to the Issues panel with the layout findings.
  const sceneFindings = useMemo(() => nativeFindings(objects, DEFAULT_LIBRARY, { buildings: sceneBuildings }), [objects, sceneBuildings])
  const redSet = useMemo(() => new Set([...findingKeys(findings, 'red'), ...nativeFindingKeys(sceneFindings, 'red')]), [findings, sceneFindings])
  const amberSet = useMemo(() => new Set([...findingKeys(findings, 'amber'), ...nativeFindingKeys(sceneFindings, 'amber')]), [findings, sceneFindings])
  const publishFindings = usePlacementFindings(s => s.publish)
  const clearFindings = usePlacementFindings(s => s.clear)
  const siteName = site?.name ?? null
  useEffect(() => {
    if (siteId && siteName) publishFindings({ id: siteId, name: siteName }, findings, sceneFindings)
    else clearFindings()
  }, [siteId, siteName, findings, sceneFindings, publishFindings, clearFindings])
  useEffect(() => () => clearFindings(), [clearFindings])

  // Ground: tile range around the SITE origin sized to the extent, stitched
  // once per (site, size). Keyed on the quantised half-size, not the layout
  // object: a parameter edit rebuilds the layout every time, and refetching
  // 36 tiles because a genset gained an enclosure is the one thing this
  // must not do.
  const origin: LngLat | null = site ? site.origin : null
  const ground = useMemo(() => {
    if (!origin || !halfSizeM) return null
    const z = zoomFor(origin.lat, halfSizeM)
    const range = tileRangeAround(origin, halfSizeM, z)
    return { range, extent: mosaicExtent(origin, range), z }
  }, [origin, halfSizeM])

  const [texture, setTexture] = useState<THREE.CanvasTexture | null>(null)
  const [tileStatus, setTileStatus] = useState<string>('')
  // 'failed' when the mosaic rejected OR not one tile arrived (offline):
  // the ground then falls back to the terrain hillshade (Task 5.6).
  const [imageryState, setImageryState] = useState<'loading' | 'ok' | 'failed'>('loading')
  useEffect(() => {
    if (!ground) return
    let cancelled = false
    setTexture(null)
    setImageryState('loading')
    setTileStatus(`fetching ${tileCount(ground.range)} tiles at z${ground.z}…`)
    buildGroundMosaic(ground.range).then(({ canvas, missing }) => {
      if (cancelled) return
      if (missing >= tileCount(ground.range)) {
        setImageryState('failed')
        setTileStatus('imagery unavailable: no tile loaded')
        return
      }
      setImageryState('ok')
      const t = new THREE.CanvasTexture(canvas)
      t.colorSpace = THREE.SRGBColorSpace
      t.anisotropy = 8
      setTexture(t)
      setTileStatus(`${tileCount(ground.range)} tiles at z${ground.z}${missing ? ` · ${missing} missing` : ''}`)
    }).catch((err: unknown) => {
      if (cancelled) return
      setImageryState('failed')
      setTileStatus(`imagery unavailable: ${err instanceof Error ? err.message : String(err)}`)
    })
    return () => { cancelled = true }
  }, [ground])
  useEffect(() => () => { texture?.dispose() }, [texture])
  const imageryFailed = imageryState === 'failed'

  // The ground surface follows the terrain once the context is in.
  const groundGeometry = useMemo(() => (terrain && siteOrigin && ground
    ? heightmapToDisplacement(terrain, siteOrigin, ground.extent, baseHeight)
    : null), [terrain, siteOrigin, ground, baseHeight])
  useEffect(() => () => { groundGeometry?.dispose() }, [groundGeometry])

  // Offline degrade (Task 5.6): no imagery → a hillshade of the cached
  // terrain, mapped onto the ground extent through the texture transform
  // (the grid spans the padded boundary bbox, the ground the union extent;
  // clamped at the edges like groundHeightAt).
  const mode = groundMode(context, !imageryFailed)
  const hillshadeTexture = useMemo(() => {
    if (mode !== 'hillshade' || !terrain || !siteOrigin || !ground || typeof document === 'undefined') return null
    const t = new THREE.CanvasTexture(hillshadeCanvas(terrain))
    const [minLng, minLat, maxLng, maxLat] = terrain.bbox
    const sw = fromLocal(siteOrigin, { x: ground.extent.west, y: ground.extent.south })
    const ne = fromLocal(siteOrigin, { x: ground.extent.east, y: ground.extent.north })
    t.wrapS = THREE.ClampToEdgeWrapping
    t.wrapT = THREE.ClampToEdgeWrapping
    t.offset.set((sw.lng - minLng) / (maxLng - minLng || 1), (sw.lat - minLat) / (maxLat - minLat || 1))
    t.repeat.set((ne.lng - sw.lng) / (maxLng - minLng || 1), (ne.lat - sw.lat) / (maxLat - minLat || 1))
    t.colorSpace = THREE.SRGBColorSpace
    return t
  }, [mode, terrain, siteOrigin, ground])
  useEffect(() => () => { hillshadeTexture?.dispose() }, [hillshadeTexture])
  const groundTexture = mode === 'imagery' ? texture : mode === 'hillshade' ? hillshadeTexture : null

  // ── Site distances (S3) ──────────────────────────────────────────────────
  // The map document holds the routes; the lifecycle loads it (and flushes a
  // pending write when the view closes), the distances follow it and the layout.
  useMapLayoutLifecycle(currentProject)
  const mapDoc = useMapLayoutStore(s => s.docFor(currentProject))
  const setSiteRoute = useMapLayoutStore(s => s.setSiteRoute)
  const distances = useMemo(
    () => (siteOrigin ? siteDistances(objects, mapDoc.routes, siteOrigin) : new Map<string, SiteDistance>()),
    [objects, mapDoc, siteOrigin],
  )
  const distanceOf = (o: SiteObject): SiteDistance | undefined => { const k = edgeKeyOf(o); return k ? distances.get(k) : undefined }
  // The project setting (metadata.json, through the list query every project
  // surface shares); every derivation's result goes where the map's go.
  const qc = useQueryClient()
  const { data: projects = [] } = useQuery({
    queryKey: ['projects'], queryFn: () => projectsApi.list(), staleTime: 30_000, enabled: !!currentProject,
  })
  const deriveLengths = (projects as ProjectInfo[]).find(p => p.name === currentProject)?.settings?.derive_lengths_from_geometry ?? false
  useEffect(() => {
    setLengthsDerivedSink((_project, r) => applyLengthsDerived(qc, r, 'site geometry'))
    return () => setLengthsDerivedSink(null)
  }, [qc])
  // A placement change (a gizmo drag settling, Arrange, Arrange all) notes the
  // keys it wrote; once the layout has rebuilt from them, every member branch
  // at a moved end gets its straight site route — unless the user drew one —
  // and, with the setting on, its length follows after the PUT. A transformer
  // gets the route (the map shows it) and no length (PyPSA has none).
  const movedKeys = useRef(new Set<string>())
  const notePlacementChange = useCallback((keys: Iterable<string>) => { for (const k of keys) movedKeys.current.add(k) }, [])
  useEffect(() => {
    if (movedKeys.current.size === 0 || !layout || !siteOrigin) return
    const moved = movedKeys.current
    movedKeys.current = new Set()
    if (!deriveLengths || !currentProject) return
    const yards = yardsOf(objects)
    for (const o of affectedBranches(objects, moved)) {
      const key = edgeKeyOf(o)
      const pts = siteRoutePoints(o, yards, siteOrigin)
      if (!key || !pts) continue
      if (setSiteRoute(currentProject, key, pts) && !key.startsWith('tr:')) queueLengthFromGeometry(currentProject, key)
    }
  }, [layout]) // eslint-disable-line react-hooks/exhaustive-deps

  const [hovered, setHovered] = useState<string | null>(null)
  // Walk the campus (S5): first-person controls replace the orbit while on;
  // leaving (Escape releases the pointer) puts the orbit back where it was.
  const [walking, setWalking] = useState(false)
  useEffect(() => { setWalking(false) }, [siteId])
  // Stable, so the memoised object meshes re-render only when their own props change.
  // The proposal under review (the scene query is read above, before the layout).
  const proposal = useSceneProposal(s => s.proposal)
  const sitePartSelection = useUIStore(s => s.sitePartSelection)
  const setSitePartSelection = useUIStore(s => s.setSitePartSelection)
  const previewBuildings = proposal && site && proposal.site_id === site.id ? proposal.preview.buildings : null
  const sceneContext = useMemo(() => {
    if (!context) return null
    const ids = sceneOsmIds([...acceptedBuildings, ...(previewBuildings ?? [])])
    return ids.size ? { ...context, buildings: context.buildings.filter(b => !ids.has(b.id)) } : context
  }, [context, acceptedBuildings, previewBuildings])

  // SC-02d: Shift+click a placed item of a scene-enabled Site picks it for group editing or detach
  // (the Model panel's "Placed equipment" list is the keyboard path); a plain click selects as before.
  const picked = useModelProposal(s => s.picked)
  const togglePicked = useModelProposal(s => s.togglePicked)
  const clearPicked = useModelProposal(s => s.clearPicked)
  const pickedSet = useMemo(() => new Set(picked && site && picked.siteId === site.id ? picked.keys : []), [picked, site])
  const onSelectObject = useCallback((obj: SiteObject, shift: boolean) => {
    const key = objectKey(obj)
    if (clickPicks(shift, !!site, !!scenePlacements?.[key])) { if (site) togglePicked(site.id, key); return }
    setSelectedComponent({ type: obj.type, name: obj.name })
  }, [setSelectedComponent, site, scenePlacements, togglePicked])
  const labelRefs = useRef<Record<string, HTMLDivElement | null>>({})
  // The needs-input triangle over each asset that has one and no open label (the label carries it in words).
  const needsRefs = useRef<Record<string, HTMLDivElement | null>>({})

  // ── Empty states ──────────────────────────────────────────────────────────
  if (isLoading) {
    return <div className="flex h-full items-center justify-center text-[12px] text-muted">Loading network…</div>
  }
  if (!site) {
    // SC-07 S5b R6: an empty Site 3D is still Site 3D opened (the ACK target); a loading one is not.
    return allLoaded
      ? <div className="contents" {...site3dAssurance(currentProject)}><SiteEmptyState loading={false} /></div>
      : <SiteEmptyState loading />
  }
  if (!layout || !ground || !siteExtent || !plotExtent || !fit) {
    // SC-07 S5b R6: a site with no placed bus is Site 3D opened too (its own empty state).
    return (
      <div className="contents" {...site3dAssurance(currentProject)}>
        <CanvasEmptyState overlay={false} title={`${site.name} has no placed bus`} testId="site-no-bus-state"
          action={{ label: 'Open Satellite view', onClick: () => useUIStore.getState().setCanvasView('satellite') }}>
          Add a placed bus to this site: in Satellite view, click the boundary, then Edit buses.
        </CanvasEmptyState>
      </div>
    )
  }

  const legend = withPlaceholderNote(legendFor(objects, DEFAULT_LIBRARY), objects, sitesDoc.asset_footprints)
  // Where the library, not the model, is the limit (S4): one line in the overlay.
  const gapLine = libraryGapLine(libraryGaps(objects))
  const selectedName = selectedComponent?.name ?? null
  const selectedType = selectedComponent?.type ?? null
  const selectedKey = selectedType && selectedName ? `${selectedType}:${selectedName}` : null
  const selectedObj = objects.find(o => objectKey(o) === selectedKey) ?? null
  const selectedPlacedKey = selectedKey && layout.placed.includes(selectedKey) ? selectedKey : null
  const labelObjects = objects.filter(o => { const k = objectKey(o); return k === selectedKey || k === hovered })
  // The at-rest badges: the needs triangle and the Assumed dot (the open label says both in words instead).
  const needsObjects = objects.filter(o => {
    const k = objectKey(o), m = marks.byAsset.get(k)
    return !!(m?.needs || m?.assumed) && k !== selectedKey && k !== hovered
  })

  return (
    // tabIndex -1: a click gives the view focus, so Esc here clears the picks (never stopping another Esc handler).
    <div className="relative h-full w-full bg-canvas outline-none" data-site-pane tabIndex={-1} {...site3dAssurance(currentProject)}
      onKeyDown={e => { if (e.key === 'Escape' && pickedSet.size > 0) clearPicked() }}>
      {/* key: a new site gets a fresh camera; a parameter edit does not. */}
      <Canvas
        key={site.id}
        className="site3d-canvas"
        shadows
        dpr={[1, 2]}
        camera={{ fov: 45, near: 1, far: 50_000 }}
        onPointerMissed={() => setSelectedComponent(null)}
      >
        <color attach="background" args={[colourOf('--color-scene-sky')]} />
        <hemisphereLight args={['white', colourOf('--color-scene-sky-ground'), 0.6]} />
        <directionalLight
          position={toScene(-halfSizeM, -halfSizeM * 0.6, halfSizeM * 1.4)}
          intensity={1.6}
          castShadow
          shadow-mapSize={[2048, 2048]}
          shadow-camera-left={-halfSizeM}
          shadow-camera-right={halfSizeM}
          shadow-camera-top={halfSizeM}
          shadow-camera-bottom={-halfSizeM}
          shadow-camera-near={1}
          shadow-camera-far={halfSizeM * 5}
          shadow-normalBias={1.5}
          shadow-bias={-0.0002}
        />
        <Ground
          extent={ground.extent}
          texture={groundTexture}
          textureKind={mode === 'hillshade' ? 'hillshade' : 'imagery'}
          geometry={groundGeometry}
          onMiss={() => setSelectedComponent(null)}
        />
        {mode === 'imagery' && plotExtent && halfSizeM > 3 * halfSizeFor(plotExtent) && (
          <PlotDetail origin={site.origin} halfSizeM={2 * halfSizeFor(plotExtent)} terrain={terrain}
            baseHeight={baseHeight} onMiss={() => setSelectedComponent(null)} />
        )}
        {sceneContext && <ContextScenery context={sceneContext} origin={site.origin} heightAt={heightAt} />}
        <NativeBuildings accepted={acceptedBuildings} preview={previewBuildings} heightAt={heightAt}
          selectedId={sitePartSelection?.kind === 'building' ? sitePartSelection.id : null}
          onSelect={id => setSitePartSelection({ kind: 'building', id })} />
        <BoundaryRibbon site={site} heightAt={heightAt} />
        <ObjectRegistryContext.Provider value={registry}>
        {objects.map(o => {
          const key = objectKey(o)
          const isSelected = key === selectedKey
          const mesh = (
            <SiteObjectMesh
              key={key}
              obj={o}
              selected={isSelected}
              hovered={key === hovered}
              outside={redSet.has(key)}
              warn={amberSet.has(key)}
              dimmed={marks.byAsset.get(key)?.dimmed ?? false}
              picked={pickedSet.has(key)}
              pivot={isSelected}
              flowPath={distanceOf(o)?.path ?? null}
              onHover={setHovered}
              onSelect={onSelectObject}
            />
          )
          // Each object stands at the ground height under its origin; the
          // lift is a translation-only parent, so the pivot's LOCAL matrix
          // still holds exactly the placement (x, heading, z).
          const lift = heightAt(o.origin[0], o.origin[1])
          if (!isSelected) return <group key={`lift:${key}`} position={[0, lift, 0]}>{mesh}</group>
          // The selected object carries the gizmo (D7): translate in the
          // ground plane, rotate about the vertical, no scaling.
          return (
            <group key={`lift:${key}`} position={[0, lift, 0]}>
              {/* An object on a roof follows its hall; it has no placement of its own to move. */}
              <SelectedPivot obj={o} enabled={!readOnly && !o.elevation}
                onCommit={p => { setPlacement(currentProject, site.id, key, p); notePlacementChange([key]) }}>
                {mesh}
              </SelectedPivot>
            </group>
          )
        })}
        </ObjectRegistryContext.Provider>
        {walking ? (
          <WalkControls
            start={{ x: (plotExtent.x0 + plotExtent.x1) / 2, y: (plotExtent.y0 + plotExtent.y1) / 2 }}
            heightAt={heightAt}
            onExit={() => setWalking(false)}
          />
        ) : (
          <OrbitControls
            makeDefault
            maxPolarAngle={Math.PI / 2 - 0.05}
            minDistance={20}
            maxDistance={halfSizeM * 8}
            enableDamping
          />
        )}
        <FitCamera bounds={plotExtent} />
        <ThumbnailCapture nonce={captureNonce} bounds={plotExtent} onPng={onPng} />
        <DropTargetRegistrar siteId={site.id} />
        <LabelTracker keys={labelObjects.map(objectKey)} refs={labelRefs} results={resultsStore} objects={objects} />
        <LabelTracker keys={needsObjects.map(objectKey)} refs={needsRefs} results={resultsStore} objects={objects} />
        {DEBUG_ENABLED && <Site3dDebugHook objects={objects} site={site} context={context} groundMode={mode} heightAt={heightAt} results={resultsStore} eased={easedRef} />}
        <SiteResultsDriver out={resultsStore} project={currentProject} current={solved} freshSince={freshSince} objects={objects} components={components} />
        <ResultsLayer store={resultsStore} registry={registry} debug={easedRef} />
      </Canvas>

      {/* Hover / selection labels (LabelTracker positions them every frame). */}
      <div className="pointer-events-none absolute inset-0 z-[300] overflow-hidden">
        {needsObjects.map(o => {
          const key = objectKey(o), { needs, assumed } = marks.byAsset.get(key)!
          return (
            <div key={`needs:${key}`} ref={el => { needsRefs.current[key] = el }} data-testid="site-needs"
              className="absolute left-0 top-0 flex items-center gap-0.5" style={{ visibility: 'hidden' }}>
              {needs && <NeedsBadge needs={needs} size={14} />}
              {assumed && <AssumedBadge words={assumed.words} size={9} />}
            </div>
          )
        })}
        {labelObjects.map(o => {
          const key = objectKey(o)
          return (
            <div key={key} ref={el => { labelRefs.current[key] = el }} data-testid="site-label"
              className="absolute left-0 top-0 whitespace-nowrap rounded bg-bg/95 border border-border px-2 py-1 text-[11px] text-text shadow"
              style={{ visibility: 'hidden' }}>
              <div className="font-semibold">{o.name}{fit.outside.includes(key) ? <span className="ml-2 text-[10px] text-accent">outside the boundary</span> : null}</div>
              <div className="text-muted">{o.summary}</div>
              {/* A branch's site distance (S3): "TR1 → Campus 33 kV · 86 m". */}
              {(() => { const d = distanceOf(o); return d ? <div data-testid="site-distance" className="text-muted" title={distanceTitle(d)}>{distanceLabel(o, d)}</div> : null })()}
              {/* The layout findings about this object, in words (S2: never outline-only). */}
              {findings.filter(f => f.key === key && f.kind !== 'outsideBoundary').map(f => (
                <div key={`${f.kind}:${f.other ?? ''}`} className="text-[10px] text-accent">{f.message}</div>
              ))}
              {sceneFindings.filter(f => f.key === key).map(f => (
                <div key={`native:${f.kind}:${f.other ?? ''}`} className="text-[10px] text-accent">{f.message}</div>
              ))}
              {/* The needs-input triangle, the Assumed dot and the lens, in words (UX GO 6, 7). */}
              {(() => {
                const m = marks.byAsset.get(key)
                return <>
                  {m?.needs && <div data-testid="site-label-needs" className="flex items-center gap-1 text-[10px] text-text"><NeedsTriangle blocking={m.needs.blocking} />{m.needs.words}</div>}
                  {m?.assumed && <div data-testid="site-label-assumed" className="flex items-center gap-1 text-[10px] text-text"><AssumedDot />{m.assumed.words}</div>}
                  {m?.dimmed && marks.lensName && <div className="text-[10px] text-muted">Not used by {marks.lensName}</div>}
                </>
              })()}
              {/* The result at this snapshot (LabelTracker writes it every frame). */}
              <div data-result-line className="text-text empty:hidden" />
            </div>
          )
        })}
      </div>

      {/* The control strip with the legend under it, stacked so a wrapped
          strip (a narrow pane) pushes the legend down instead of hiding under it. */}
      <div className="pointer-events-none absolute left-3 top-12 z-[400] flex max-h-[calc(100%-7.5rem)] max-w-[calc(100%-24px)] flex-col items-start gap-1.5 overflow-y-auto [&>*]:pointer-events-auto [&>*]:shrink-0">
        <SiteOverlay
          sites={sitesDoc.sites}
          site={site}
          onPickSite={id => { setActiveSiteId(id); writeActiveSite(currentProject, id) }}
          assetCount={objects.filter(o => !DEFAULT_LIBRARY.find(t => t.id === o.kind)?.flags?.infrastructure).length}
          fit={fit}
          unplacedMembers={unplacedMembers}
          dispatchFresh={solved}
          libraryGaps={gapLine}
          periods={period != null ? { years, value: period, hidden: hidden.size, onChange: y => useUIStore.getState().setSitePeriod(y) } : undefined}
          onSnapshot={currentProject ? () => setCaptureNonce(n => n + 1) : undefined}
          sceneExport={currentProject ? sceneExport : undefined}
          walking={walking}
          onToggleWalk={() => setWalking(w => !w)}
          selectedPlacedKey={selectedPlacedKey}
          canArrange={allLoaded}
          onArrange={() => {
            const placed = objects.filter(o => !o.elevation).map(o => ({ key: objectKey(o), origin: o.origin, heading: o.heading }))
            arrangeAll(currentProject, site.id, placed, layout.orphans)
            notePlacementChange(placed.map(p => p.key))
          }}
          placedCount={layout.placed.length}
          onArrangeAll={() => {
            // Everything by the rules, as if nothing had ever been moved: the
            // layout rebuilt with no placements, written as the new placements.
            const fresh = buildSiteLayout({ buses: memberInputs, generators, storageUnits, stores, loads, transformers, lines, links, footprints: sitesDoc.asset_footprints, busCarrier, sizing, away: site ? awayOf(site) : undefined })
            const placed = fresh.objects.filter(o => !o.elevation).map(o => ({ key: objectKey(o), origin: o.origin, heading: o.heading }))
            rearrangeAll(currentProject, site.id, placed)
            notePlacementChange(placed.map(p => p.key))
          }}
          onResetPlacement={() => { if (selectedPlacedKey) removePlacement(currentProject, site.id, selectedPlacedKey) }}
        />

        <ExampleSiteNotice fromSite3D className="max-w-72 rounded bg-bg/95 px-2 py-1" />
        <SiteScenePanel site={site} contextBuildings={context?.buildings ?? null} current={solved} freshSince={freshSince} />
        {selectedComponent && showFootprintEditor && <AssetFootprintEditor key={`footprint:${selectedComponent.type}:${selectedComponent.name}`} componentClass={selectedComponent.type} name={selectedComponent.name} />}
        <p className="max-w-72 rounded bg-bg/95 px-2 py-1 text-[10px] text-muted">Library dimensions are estimates unless a user-entered envelope is provided. Fit checks do not certify clearances or compliance.</p>
        {/* Legend — under the picker; the result bands only while results show. */}
        {/* The lens chip sits on the legend, in all three canvases. */}
        <CanvasLensChip />
        {legend.length > 0 && <SiteLegend entries={legend} results={resultsStore} shown={marks.shown} />}
        {/* The placement check's findings, in words, each a deep link (S2). */}
        {site.buses.length === 0 || filling === site.id
          ? <SiteEmptyNotice site={site} query={qBuses} />
          : <SiteLayoutFindings findings={findings} unresolved={layout.unresolved} native={sceneFindings} />}
        {/* Results readout under the legend, only while results show (spec §6.4:
            not hover-only). In this column it never covers the control strip;
            collapsed by default in a narrow pane so it does not cover the scene. */}
        <div className="w-[min(22rem,100%)]">
          <SiteResultsReadout store={resultsStore} objects={objects} distances={distances} />
        </div>
        {/* SC-03: the scene's buildings and groups at the snapshot, native values in words. */}
        <div className="w-[min(22rem,100%)]">
          <SceneResultsPanel project={currentProject} siteId={site.id} current={solved} freshSince={freshSince}
            scene={sceneQuery.data?.state === 'enabled' ? sceneQuery.data : null} />
          <LoadPfShort className="px-3 py-1" />
        </div>
      </div>

      {/* Attribution — bottom-right above the snapshot bar: required for the
          Esri tiles, and ODbL requires the OSM credit whenever its data is
          drawn (the context scenery). */}
      <div className="absolute right-3 bottom-12 z-[400] max-w-[45%] rounded bg-bg/80 px-1.5 py-0.5 text-right text-[10px] text-muted">
        {tileStatus ? `${tileStatus} · ` : ''}
        {contextStatus ? <span data-testid="context-status">{contextStatus} · </span> : null}
        {contextFailure !== null && (
          <span data-testid="context-status">
            {CONTEXT_UNREACHABLE_COPY}{' '}
            <button type="button" data-testid="context-retry" className="text-link underline underline-offset-2 disabled:opacity-50 disabled:no-underline"
              disabled={readOnly || contextBusy}
              onClick={() => { forceContextRef.current = true; setContextNonce(n => n + 1) }}>
              › Retry
            </button>{' '}
            <button type="button" data-testid="context-details-toggle" aria-expanded={contextDetails}
              className="underline decoration-dotted hover:text-text" onClick={() => setContextDetails(v => !v)}>
              Details
            </button>
            {contextDetails && <span data-testid="context-details" className="block break-words">{contextFailure}</span>}
            {' · '}
          </span>
        )}
        {currentProject && contextFailure === null && (
          <>
            <button
              type="button"
              data-testid="context-refresh"
              className="underline decoration-dotted hover:text-text disabled:no-underline disabled:opacity-50"
              disabled={readOnly || contextBusy}
              title={readOnly ? 'Read-only: the site context cannot be refetched now' : 'Fetch the OpenStreetMap buildings, lines and terrain for this site again'}
              onClick={() => { forceContextRef.current = true; setContextNonce(n => n + 1) }}
            >
              Refresh context
            </button>
            {' · '}
          </>
        )}
        {/* The OSM credit is not taken from the document: ODbL requires it
            whenever OSM data is drawn, whatever the cache says. */}
        {[ESRI_ATTRIBUTION, ...(context ? [OSM_ATTRIBUTION] : []), ...(context?.attribution ?? []).filter(a => !/openstreetmap/i.test(a)), MODELS_ATTRIBUTION].join(' · ')}
      </div>
    </div>
  )
}
