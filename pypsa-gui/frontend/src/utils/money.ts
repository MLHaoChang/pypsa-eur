// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT

/** The one money notation (UX-RULES-1107): "€ 1.2 m", "€ 350 k", "€ 900".
 *  The report's `chapters.fmt_eur_short` writes the same strings (a backend test pins it). */
const NBSP = '\u00a0'

export const SYMBOL: Record<string, string> = { EUR: '€', USD: '$', GBP: '£' }

const sig = (v: number, digits: number) =>
  Number.isFinite(v) ? v.toLocaleString('en', { maximumSignificantDigits: digits }) : '–'

/** Money in short form, unsigned (callers write the minus): "€ 1.2 m", "€ 350 k", "€ 900". */
export function money(v: number, currency?: string | null): string {
  const cur = currency ? (SYMBOL[currency] ?? currency) : ''
  const a = Math.abs(v)
  const body = a >= 1e6 ? `${sig(a / 1e6, 2)}${NBSP}m` : a >= 1e3 ? `${sig(a / 1e3, 3)}${NBSP}k` : sig(a, 3)
  return cur ? `${cur}${NBSP}${body}` : body
}

/** A price per unit ("€ 1.73", "€ 439", "€ 1,150"): never abbreviated to k/m, since
 *  "€ 1.2 k/t" misreads (UX 30, issue 28a). Below 1,000 it is `money`'s three figures; from
 *  1,000 a whole number with thousands separators. Signed, the minus before the symbol
 *  ("-€ 1,150", ruling (ad)). The caller appends the unit ("/kg", "/t"). */
export function unitPrice(v: number, currency?: string | null): string {
  const a = Math.abs(v)
  let unsigned: string
  if (a < 1e3 || !Number.isFinite(a)) unsigned = money(a, currency)
  else {
    const cur = currency ? (SYMBOL[currency] ?? currency) : ''
    const body = Math.round(a).toLocaleString('en')
    unsigned = cur ? `${cur}${NBSP}${body}` : body
  }
  return signFirst(v, unsigned)
}

/** The minus before the currency symbol for a loss, never on a figure that rounds to zero (ruling (ad)). */
function signFirst(v: number, unsigned: string): string {
  return v < 0 && /[1-9]/.test(unsigned) ? `-${unsigned}` : unsigned
}

/** `money`'s notation, signed the same way: "-€ 4.6 m". */
export function signedMoney(v: number, currency?: string | null): string {
  return signFirst(v, money(v, currency))
}

/** A change between two cash positions (UX UI-COHESION): `signedMoney`'s notation with a "+" on a gain,
 *  so it reads against the "-" on a loss: "+€ 1.2 m", "-€ 350 k". Levels stay on `signedMoney`. */
export function signedChange(v: number, currency?: string | null): string {
  const s = signedMoney(v, currency)
  return v > 0 && /[1-9]/.test(s) ? `+${s}` : s
}

/** A backend unit for a euro figure in the symbol notation ("EUR/MW" → "€/MW"); any other unit as sent. */
export const euroUnit = (unit: string): string => (unit.startsWith('EUR/') ? `${SYMBOL.EUR}${unit.slice(3)}` : unit)

/** A backend sentence's money years in the same notation ("2025 EUR price data" → "2025 € price data").
 *  Only a year followed by EUR: a refusal or a currency name keeps its code. */
export const euroYears = (text: string): string => text.replace(/\b(\d{4}) EUR\b/g, `$1 ${SYMBOL.EUR}`)
