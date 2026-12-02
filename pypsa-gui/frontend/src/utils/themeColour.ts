// Canvas, map and 3D colours are hex strings: callers add an alpha suffix
// (`${colour}22`), Leaflet and three.js cannot read `var(--…)`. So each one is a
// light/dark pair picked from `<html data-theme>` when it is read (THEME-LIGHT-1,
// slice (c)). A component that draws one subscribes with `useThemeTick()` (utils/useThemeTick.ts, kept apart so this file stays React-free), so a
// theme toggle repaints it.

export function isDarkTheme(): boolean {
  return typeof document !== 'undefined' && document.documentElement.dataset.theme === 'dark'
}

/** The light or the dark hex, for the theme the page shows right now. */
export const themed = (light: string, dark: string): string => (isDarkTheme() ? dark : light)

// ── Canvas hex pairs ─────────────────────────────────────────────────────────
// Light hex (the one the tables hold, pinned to the `--color-carrier-*` light
// tokens by components/charts/chartThemeTokens.test.ts) -> its dark partner. A
// hex that has a carrier token maps to that token's dark value (the test pins
// that too); the rest are the same hue one step lighter, ≥ 4.5 : 1 on the dark
// canvas.
export const DARK_HEX: Readonly<Record<string, string>> = {
  '#22c55e': '#86efac', '#16a34a': '#4ade80', '#15803d': '#22c55e',
  '#b91c1c': '#f87171', '#dc2626': '#ff8b8b', '#a855f7': '#d8b4fe',
  '#0284c7': '#38bdf8', '#64748b': '#7f8ea3', '#0e7490': '#22d3ee',
  '#ea580c': '#fb923c', '#7c3aed': '#c084fc', '#6d28d9': '#c4b5fd',
  '#0891b2': '#67e8f9', '#0d9488': '#2dd4bf', '#f97316': '#fdba74',
  '#c2410c': '#f97316', '#f59e0b': '#fbbf24', '#d97706': '#f59e0b',
  '#2563eb': '#60a5fa', '#475569': '#94a3b8', '#0f766e': '#14b8a6',
  '#0369a1': '#0ea5e9', '#5b21b6': '#a78bfa', '#e60012': '#ff5252',
  '#ec4899': '#f472b6', '#06b6d4': '#a5f3fc', '#84cc16': '#bef264',
  '#f43f5e': '#fb7185', '#1e40af': '#3b82f6', '#b45309': '#fcd34d',
  '#a16207': '#eab308', '#374151': '#b9a7a9', '#ef4444': '#fca5a5', '#2f81f7': '#7aa7ff', '#65a30d': '#a3e635', '#4d7c0f': '#84cc16',
}

/** A canvas hex for the current theme; a hex with no partner stays as it is. */
export const canvasHex = (light: string): string =>
  isDarkTheme() ? DARK_HEX[light.toLowerCase()] ?? light : light
