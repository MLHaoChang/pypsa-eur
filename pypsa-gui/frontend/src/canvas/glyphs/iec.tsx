// IEC 60617 network-element glyphs (expert-catalogue spec §5.1 "Glyph parity"):
// drawn at the palette's 15 px on a 20-unit box, stroke in currentColor, so the
// SLD symbol, the map marker and the palette tile match. Registered in ./index.tsx.

const box = { width: 15, height: 15, viewBox: '0 0 20 20', fill: 'none', stroke: 'currentColor', strokeLinecap: 'round' as const }

/** Shunt element: a branch from the bus down through a capacitor to earth. */
const ShuntGlyph = () => (
  <svg {...box} strokeWidth="1.6">
    <path d="M10 2 V8 M5 8 H15 M5 11 H15 M10 11 V15 M6 15 H14 M7.5 17 H12.5 M9 19 H11" />
  </svg>
)

/** Series reactor: a line broken by the IEC reactor (a quarter-turn loop). */
const SeriesReactorGlyph = () => (
  <svg {...box} strokeWidth="1.6">
    <path d="M2 10 H6 M10 4 V10 M14 10 H18" />
    <path d="M10 10 H6 A4 4 0 1 0 10 6" />
  </svg>
)

/** Switch (disconnector): an open blade between two contacts. */
const SwitchGlyph = () => (
  <svg {...box} strokeWidth="1.6">
    <path d="M2 13 H6 M14 13 H18 M6 13 L13.5 6.5" />
    <circle cx="14" cy="13" r="1" fill="currentColor" />
  </svg>
)

/** Tap-changing transformer: the two-winding symbol with the IEC variable arrow. */
const TapTransformerGlyph = () => (
  <svg {...box} strokeWidth="1.5">
    <circle cx="7" cy="10" r="4" />
    <circle cx="13" cy="10" r="4" />
    <path d="M3 17 L17 3 M17 3 H13.5 M17 3 V6.5" />
  </svg>
)

export const IEC_GLYPHS = {
  shunt: <ShuntGlyph />,
  series_reactor: <SeriesReactorGlyph />,
  switch: <SwitchGlyph />,
  tap_transformer: <TapTransformerGlyph />,
}
