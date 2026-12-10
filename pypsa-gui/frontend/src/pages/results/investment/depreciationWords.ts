// Plain names for the depreciation class codes (`FinanceInputs.depreciation_class_by_asset`),
// so §7 shows words with the code beside them as the source. Codes are defined in
// `backend/services/finance/tax_layers.py`; an unknown code gets no name, never a guess.
const years = (n: string) => `${n} year${n === '1' ? '' : 's'}`

const FORMS: Array<[RegExp, (m: RegExpMatchArray) => string]> = [
  [/^macrs_(\d+)$/, m => `US MACRS, ${years(m[1])}, half-year convention`],
  [/^sl_(\d+)$/, m => `Straight-line over ${years(m[1])}, half-year convention`],
  [/^afa_(\d+)$/, m => `Straight-line over ${years(m[1])}, pro rata by month from the commercial operation date`],
  [/^slm_(\d+)$/, m => `Straight-line over ${years(m[1])}, time-proportional`],
  [/^db_([\d.]+)_(\d+)$/, m => `Declining balance at ${Number((parseFloat(m[1]) * 100).toPrecision(8))} %, then straight-line, over ${years(m[2])}`],
  [/^cca_(.+)$/, m => `Canadian CCA, class ${m[1]}`],
]

/** The plain name of a depreciation class code, or null when it is not a known form. */
export function depreciationName(code: string): string | null {
  const c = code.trim()
  for (const [re, name] of FORMS) {
    const m = c.match(re)
    if (m) return name(m)
  }
  return null
}
