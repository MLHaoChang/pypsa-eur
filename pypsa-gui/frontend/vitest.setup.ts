// Registers @testing-library/react's per-test DOM cleanup explicitly.
//
// @testing-library/react only self-registers `afterEach(cleanup)` when it
// finds a global `afterEach` (see its dist source: `typeof afterEach ===
// 'function'`). This suite runs with `globals: false` (see vite.config.ts),
// so that global is never defined and the library's auto-cleanup silently
// never ran: every `render()` call from every `it()` block in a file stayed
// mounted in `document.body`, so later `screen` queries in the same file
// could match stale nodes left by earlier tests. Dialog.test.tsx was the
// first file to call `render()` more than once per file and is what
// surfaced this.
import { afterEach, beforeAll, vi } from 'vitest'
import { cleanup } from '@testing-library/react'

afterEach(() => {
  cleanup()
  localStorage.clear()
})

// jsdom does not implement ResizeObserver. recharts' `ResponsiveContainer`
// constructs one unconditionally in a passive effect on mount
// (`new ResizeObserver(callback)` — see
// node_modules/recharts/es6/component/ResponsiveContainer.js), so every
// results-tab test that renders a chart (LoadFlow, LostLoadTab,
// AggregatedOverview, StorageCycling, DispatchStack, Dispatch, Prices,
// shared.tsx, Economics, Curtailment, CapacityExpansion all use
// `ResponsiveContainer`) throws an uncaught `ReferenceError` before a single
// assertion runs. React treats the throw in that passive effect as fatal and
// unmounts the whole tree, so `screen`/`container` queries see an empty
// `<body>`. A minimal observe/unobserve/disconnect stub is enough to satisfy
// the constructor call; the callback itself is never invoked because nothing
// in jsdom ever fires a resize.
class ResizeObserverStub {
  observe() {}
  unobserve() {}
  disconnect() {}
}
;(globalThis as unknown as { ResizeObserver: typeof ResizeObserverStub }).ResizeObserver = ResizeObserverStub

// The stub above is necessary but not sufficient. `ResponsiveContainer` also
// sizes itself, on the same mount effect, from
// `containerRef.current.getBoundingClientRect()` *before* any ResizeObserver
// callback would ever fire — so the callback existing and doing nothing is
// fine, but the initial rect it reads still has to be non-zero. jsdom does
// not run layout, so its default `getBoundingClientRect` always returns 0
// for every dimension on every element. recharts treats width/height of 0 as
// "not yet measured" and renders the chart's children as `null`
// (`validateWidthHeight` in generateCategoricalChart.js) rather than
// throwing — so a test would stop crashing and start passing while
// asserting against an empty chart, which is a check that passes for the
// wrong reason. Confirmed against this codebase directly: with the stub
// above but without this override, mounting AggregatedOverview's carrier
// chart produces a `.recharts-responsive-container` wrapper but zero
// `svg.recharts-surface` and zero `.recharts-bar-rectangle` nodes; adding
// this override brings those counts to non-zero. See
// task-16b-report.md for the verbatim before/after.
Element.prototype.getBoundingClientRect = () => ({
  width: 500,
  height: 500,
  top: 0,
  left: 0,
  right: 500,
  bottom: 500,
  x: 0,
  y: 0,
  toJSON() {},
})

// jsdom does not implement window.matchMedia. `useIsCoarsePointer`
// (src/hooks/useIsCoarsePointer.ts) calls `window.matchMedia('(pointer:
// coarse)')` unconditionally — with no `typeof window.matchMedia ===
// 'function'` guard, unlike ProjectsHomePage.tsx's prefers-reduced-motion
// check — from a useState initializer AND a mount effect. ChatPanel.tsx
// calls that hook unconditionally near the top of its render (used to pick
// the touch-device send affordance), so every test that mounts ChatPanel
// throws `TypeError: window.matchMedia is not a function` before a single
// assertion runs, the same fatal-passive-effect/unmount pattern the
// ResizeObserver stub above documents. `matches: false` is a deliberate
// choice, not a placeholder: it selects the mouse/trackpad (non-coarse)
// pointer path, which is the correct default for a jsdom test environment
// that has no real pointer at all. `addEventListener`/`removeEventListener`
// are stubbed as no-ops because nothing in jsdom ever fires a `change`
// event on a media query, mirroring the ResizeObserver callback never
// firing either. First needed by ChatPanel.test.tsx (Task 26).
class MediaQueryListStub implements MediaQueryList {
  matches = false
  media: string
  onchange = null
  constructor(media: string) {
    this.media = media
  }
  addEventListener() {}
  removeEventListener() {}
  addListener() {}
  removeListener() {}
  dispatchEvent() {
    return false
  }
}
window.matchMedia = (media: string) => new MediaQueryListStub(media)

// jsdom has no layout or element scrolling. Keep both browser APIs callable;
// actual transcript position and ancestor containment need the browser runner.
Element.prototype.scrollIntoView = () => {}
Element.prototype.scrollTo = () => {}

// Node ≥22 defines its own experimental `globalThis.localStorage` (behind
// `--experimental-webstorage`, on by default on the Node 25 this repo's pixi
// env ships). Vitest's jsdom environment only overrides a global name if it
// appears in its own KEYS whitelist — `localStorage`/`sessionStorage` aren't
// on it — so when the name already exists on `globalThis` (as it now does,
// natively), vitest leaves Node's version in place instead of swapping in
// jsdom's. Node's own instance here is an inert stub (`{}`, no
// getItem/setItem/clear), so any test that touches `localStorage` either
// throws in `beforeEach` (`localStorage.clear is not a function`) or every
// read/write silently no-ops. jsdom's real Storage still exists — it's just
// shadowed — reachable via the `jsdom` handle vitest's environment stashes on
// `globalThis`. Force it into place before any test runs.
const jsdomWindow = (globalThis as { jsdom?: { window?: Window } }).jsdom?.window
if (jsdomWindow && typeof jsdomWindow.localStorage?.clear === 'function') {
  Object.defineProperty(globalThis, 'localStorage', {
    value: jsdomWindow.localStorage,
    configurable: true,
    writable: true,
  })
  Object.defineProperty(globalThis, 'sessionStorage', {
    value: jsdomWindow.sessionStorage,
    configurable: true,
    writable: true,
  })
}

// Guided-mode spec §3.2 / §9. `uiStore` decides the initial Guided/Expert mode
// ONCE, at import, from what is already in localStorage — and jsdom starts
// every test file with an empty store, which is exactly a first-time user, who
// gets Guided. Every suite written before Guided mode existed describes the
// Expert workbench, so the environment models an existing user who chose
// Expert: this runs before the test file's own imports (setup files are
// evaluated first), so the store module sees it when it loads. The keys are
// cleared by the afterEach above like any other storage; the in-memory store
// keeps `expert`. Suites that test the mode itself (uiStore.uiMode.test.ts,
// uiStore.firstRunOrder.test.ts) clear storage and re-import a fresh store,
// and component suites that need Guided set `uiMode` on the store directly.
try {
  localStorage.setItem('network-diagram:ui-mode', 'expert')
  localStorage.setItem('network-diagram:ui-mode-explicit', '1')
} catch { /* a storage-less environment has no store to seed */ }
// The seed has done its job once the test file's imports (collected before
// any hook runs) have loaded the store. Drop it before the first test so that
// storage, which uiStore also re-reads at runtime (noteNewProjectCreated's
// multi-tab check), starts empty like every later test after afterEach.
beforeAll(() => {
  try {
    localStorage.removeItem('network-diagram:ui-mode')
    localStorage.removeItem('network-diagram:ui-mode-explicit')
  } catch { /* noop */ }
})

// S1b: the asset cards render from the backend's field descriptors
// (`useAssetSchema`). Every test gets them synchronously from the generated
// copy `src/test/fixtures/assetSchema.json`, which the backend test
// `test_the_frontend_fixture_matches_the_descriptors` keeps equal to
// `services/asset_schema/fields.py`. A test that wants the real hook calls
// `vi.unmock('./src/hooks/useAssetSchema')`.
// The starting values of a new unit (`useNewUnitDefaults`) come the same way, from the generated copy
// `src/test/fixtures/newUnitDefaults.json`, which the backend test
// `test_the_frontend_fixture_is_the_route_s_body` keeps equal to the route's body.
vi.mock('./src/hooks/useNewUnitDefaults', async () => {
  const fixture = (await import('./src/test/fixtures/newUnitDefaults.json')).default
  return {
    NEW_UNIT_DEFAULTS_FAILED: 'Could not read the starting values of a new unit.',
    useNewUnitDefaults: () => fixture,
    useNewUnitDefaultsState: () => ({ data: fixture, failed: false, retry: () => {} }),
  }
})

vi.mock('./src/hooks/useAssetSchema', async () => {
  const fixture = (await import('./src/test/fixtures/assetSchema.json')).default as Record<string, unknown>
  return {
    useAssetSchema: (componentClass: string | null) => ({
      data: componentClass ? fixture[componentClass] : undefined,
      isLoading: false,
      isError: false,
      unitsReady: true,
    }),
  }
})
