// The number format of the reliability diagram's figures, shared by its table and the FMECA's period table.
export const NOT_ESTABLISHED = 'Not established'

export const num = (v: number | null, digits = 2) =>
  v == null || !Number.isFinite(v) ? NOT_ESTABLISHED : String(Number(v.toPrecision(digits + 2)))
