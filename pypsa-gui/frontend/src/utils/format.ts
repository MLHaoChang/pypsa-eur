// One number-formatting module for every surface (UX overhaul S1,
// docs/superpowers/plans/2026-10-14-ux-overhaul.md §3). Moved here unchanged
// from pages/results/shared.tsx; rounding changes wait for the owner's
// sign-off on the units table, so every output below is byte-identical to the
// pre-S1 formatters.

// fmtEnergy expects MWh (PyPSA's natural unit when summing MW × hourly
// snapshots). It scales up to GWh / TWh once the magnitude crosses 1000 /
// 1e6 MWh respectively; below 1 MWh it stays in MWh (three decimals, P31 C3). The previous code
// formatted MWh as if they were Wh, producing absurd labels (e.g. 1234 MWh
// as "1.23 kWh").
export function fmtEnergy(mwh: number | null | undefined, digits = 2): string {
  if (mwh == null || !Number.isFinite(mwh)) return '—'
  const a = Math.abs(mwh)
  if (a >= 1e6) return `${(mwh / 1e6).toFixed(digits)} TWh`
  if (a >= 1e3) return `${(mwh / 1e3).toFixed(digits)} GWh`
  if (a >= 1)   return `${mwh.toFixed(digits)} MWh`
  // P31 C3: below 1 MWh stay in MWh with three decimals (not "250.00 kWh"
  // beside MWh / GWh cells), and zero reads "0 MWh" (not "0.00 kWh").
  if (mwh === 0) return '0 MWh'
  return `${mwh.toFixed(3)} MWh`
}

/** A MWh value as a bare number, for a column whose header carries the unit
 *  ("ΔEUE (MWh)"): never scaled to kWh / GWh, so the header stays true for
 *  every cell. Two decimals with grouping from 1 MWh, three below, "0" for
 *  zero, "—" for a missing value (P31 C3). */
export function fmtMwhNumber(mwh: number | null | undefined): string {
  if (mwh == null || !Number.isFinite(mwh)) return '—'
  if (mwh === 0) return '0'
  if (Math.abs(mwh) < 1) return mwh.toFixed(3)
  return mwh.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })
}

const NBSP = '\u00a0'

/** "€" + body with the minus in front of it: "-€16.31 M", never "€-16.31 M"
 *  (UX 2 (6)). A figure that rounds to zero keeps no sign. `body` is the
 *  unsigned magnitude as shown ("16.31 M", "830 k", "12"). */
export function signFirstEuro(eur: number, body: string, opts?: { space?: boolean }): string {
  // `space`: a price's money notation, "-€ 12.0" (PRICE-TILE-1); amounts stay "-€16.31 M".
  return `${eur < 0 && parseFloat(body) !== 0 ? '-' : ''}€${opts?.space ? NBSP : ''}${body}`
}

/** Euros scaled to B / M / k. The minus goes before the € ("-€16.31 M", never
 *  "€-16.31 M"; UX 2 (6)). Every euro formatter agrees on this. */
export function fmtCurrency(eur: number | null | undefined, digits = 2): string {
  if (eur == null || !Number.isFinite(eur)) return '—'
  const a = Math.abs(eur)
  const [scaled, unit] = a >= 1e9 ? [a / 1e9, ' B'] : a >= 1e6 ? [a / 1e6, ' M'] : a >= 1e3 ? [a / 1e3, ' k'] : [a, '']
  const body = scaled.toFixed(digits)
  return signFirstEuro(eur, `${body}${unit}`)
}

/** A price written outside a tile, "€ 413.20/MWh": the tiles' notation (PRICE-TILE-1) at the
 *  place's own decimals. With no `digits`, the value as entered. */
export function fmtPrice(eur: number, digits?: number, unit = 'MWh'): string {
  const body = Math.abs(eur).toLocaleString('en-US',
    { minimumFractionDigits: digits ?? 0, maximumFractionDigits: digits ?? 6 })
  return `${signFirstEuro(eur, body, { space: true })}/${unit}`
}

/** Tonnes of CO₂ as the CO₂ limit and its figures read them (DC review 02): never
 *  scaled, grouped, whole tonnes (one decimal under 10): "50,000", "7.5". */
export function fmtCo2Tonnes(t: number): string {
  return t.toLocaleString('en', { maximumFractionDigits: Math.abs(t) < 10 ? 1 : 0 })
}

/** Tonnes of product, scaled like fmtEnergy: t, kt, Mt. */
export function fmtTonnage(t: number | null | undefined, digits = 2): string {
  if (t == null || !Number.isFinite(t)) return '—'
  const a = Math.abs(t)
  if (a >= 1e6) return `${(t / 1e6).toFixed(digits)} Mt`
  if (a >= 1e3) return `${(t / 1e3).toFixed(digits)} kt`
  return `${t.toFixed(digits)} t`
}

export function fmtPower(mw: number | null | undefined, digits = 2): string {
  if (mw == null || !Number.isFinite(mw)) return '—'
  const a = Math.abs(mw)
  if (a >= 1e3) return `${(mw / 1e3).toFixed(digits)} GW`
  return `${mw.toFixed(digits)} MW`
}

// A formatted figure split into its number and its unit, so a KPI tile can
// keep the unit on the value's line at a smaller size ("136.64" + "€/MWh",
// "€2.21" + "M"). Only a leading number followed by a one-word unit is split;
// anything else — a dash, a name, "3 of 5" — comes back whole with no unit.
const VALUE_UNIT = /^([-+−]?€?[-+−]?\d[\d.,]*)\s+(\S+)$/

export function splitValueUnit(s: string): { value: string; unit: string | undefined } {
  const m = VALUE_UNIT.exec(s.trim())
  if (!m) return { value: s, unit: undefined }
  return { value: m[1], unit: m[2] }
}

// ── KPI tile rounding (owner sign-off R1, 2026-10-14) ───────────────────────
// Tiles are read at a glance, so they show three significant figures (money,
// energy, power, emissions) or one decimal (prices, %, h/yr); tables keep full
// precision. Emissions in tonnes scale to kt / Mt. Applied by
// components/Kpi.tsx to the figure it is given, so a tile and its CSV can
// never disagree by more than this display rounding.
const FIGURE = /^([-+−]?)(€?)([-+−]?)(\d[\d,]*(?:\.\d+)?)$/
// GR11-ROUND-1: the hydrogen cost tile keeps the two decimals Products and the report show.
const TWO_DECIMALS = (unit: string) => unit === '€/kg'
const ONE_DECIMAL = (unit: string) => unit === '%' || unit === 'h/yr' || (unit.startsWith('€/') && !TWO_DECIMALS(unit))

function sigFig3(x: number): string {
  if (x === 0) return '0'
  const decimals = Math.max(0, 2 - Math.floor(Math.log10(Math.abs(x))))
  // Rounding can carry into a new digit (999.6 → 1000); that is still 3 s.f.
  return x.toLocaleString('en-US', { minimumFractionDigits: decimals, maximumFractionDigits: decimals })
}

export function kpiFigure(value: string, unit: string | undefined): { value: string; unit: string | undefined } {
  const m = FIGURE.exec(value.trim())
  if (!m) return { value, unit }
  const sign = m[1] || m[3] ? '-' : ''
  const euro = m[2]
  let x = Number(m[4].replace(/,/g, ''))
  if (!Number.isFinite(x)) return { value, unit }
  let u = unit
  if (u === 'tCO₂' || u === 'tCO2') {
    if (x >= 1e6) { x /= 1e6; u = 'Mt CO₂' }
    else if (x >= 1e3) { x /= 1e3; u = 'kt CO₂' }
    else u = 't CO₂'
  }
  const digits = u !== undefined && TWO_DECIMALS(u)
    ? x.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
    : u !== undefined && ONE_DECIMAL(u)
    ? x.toLocaleString('en-US', { minimumFractionDigits: 1, maximumFractionDigits: 1 })
    : sigFig3(x)
  // PRICE-TILE-1 (owner, 2026-12-13): a price tile reads "€ 413.2/MWh", the euro sign before
  // the figure in the one money notation, the per-unit after it.
  if (u !== undefined && u.startsWith('€/')) return { value: signFirstEuro(sign ? -x : x, digits, { space: true }), unit: u.slice(1) }
  return { value: `${sign}${euro}${digits}`, unit: u }
}

/** A tile figure as one string: "47.2 MW", and a price flush with its per-unit, "€ 413.2/MWh". */
export function joinFigure(parts: { value: string; unit: string | undefined }): string {
  if (!parts.unit) return parts.value
  return parts.unit.startsWith('/') ? `${parts.value}${parts.unit}` : `${parts.value} ${parts.unit}`
}

export function cx137MoneyProbe() { return 'trial only' }
