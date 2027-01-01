import { runTemplate, TEMPLATE_IDS, type Geometry, type TemplateInput } from './templates'

// Clearances and receiver dimensions still owned by the drawing template.
const PCS_WIDTH_M = 6              // templates.ts:250
const EXHAUST_WIDTH_M = 4          // templates.ts:254
const BOP_MIN_WIDTH_M = 15         // templates.ts:259
const BOP_DEPTH_M = 16             // templates.ts:258
const COOLER_DEPTH_M = 6           // templates.ts:263
const RECEIVER_DIAMETER_M = 4      // templates.ts:417
const RECEIVERS_PER_ROW = 8        // templates.ts:417
const RECEIVER_GAP_M = 2           // templates.ts:417
const RECEIVER_HALL_GAP_M = 4      // templates.ts:419
const RECEIVER_HALL_ASPECT = 2     // templates.ts:400

export interface UnitLand {
  m2: number
  widthM: number
  depthM: number
  units: number
  method: 'full grid' | 'as drawn'
}

type Params = Geometry['params']
type Footprint = [widthM: number, depthM: number]

const num = (p: Params, key: string) => p[key] as number
const count = (amount: number, per: number) => Math.max(1, Math.ceil(amount / per))

function gridFootprint(units: number, perRow: number, unitW: number, unitD: number, gap: number): Footprint {
  const cols = Math.min(units, perRow)
  const rows = Math.ceil(units / perRow)
  return [cols * (unitW + gap) - gap, rows * (unitD + gap) - gap]
}

function unitGrid(p: Params, units: number): Footprint {
  const [w, d] = gridFootprint(units, num(p, 'perRow'), num(p, 'unitW'), num(p, 'unitD'), num(p, 'gap'))
  switch (p.extra) {
    case 'pcs': return [w + PCS_WIDTH_M, d]
    case 'stack': return [w + EXHAUST_WIDTH_M, d]
    case 'bop': return [Math.max(w, BOP_MIN_WIDTH_M), d + BOP_DEPTH_M]
    case 'coolers': return [w, d + COOLER_DEPTH_M]
    default: return [w, d]
  }
}

function tankArray(p: Params, units: number): Footprint {
  const diameter = num(p, 'diameter'), length = num(p, 'length')
  const perRow = typeof p.maxRows === 'number'
    ? Math.max(num(p, 'perRow'), Math.ceil(units / p.maxRows))
    : num(p, 'perRow')
  const width = p.axis === 'up' || p.axis === 'north' ? diameter : length
  const depth = p.axis === 'north' ? length : diameter
  return gridFootprint(units, perRow, width, depth, num(p, 'gap'))
}

function turbineArray(p: Params, units: number): Footprint {
  const rotor = num(p, 'rotorDiameter'), spacing = rotor * num(p, 'spacingD')
  const cols = Math.min(units, num(p, 'perRow'))
  const rows = Math.ceil(units / cols)
  return [(cols - 1) * spacing + rotor, (rows - 1) * spacing + rotor]
}

function plantWithReceivers(p: Params, amount: number, units: number): Footprint {
  const hallM2 = Math.max(num(p, 'minM2'), amount * num(p, 'm2PerMw'))
  const hallWidth = Math.sqrt(hallM2 * RECEIVER_HALL_ASPECT)
  const hallDepth = hallM2 / hallWidth
  const [w, d] = gridFootprint(units, RECEIVERS_PER_ROW, RECEIVER_DIAMETER_M, RECEIVER_DIAMETER_M, RECEIVER_GAP_M)
  const stackDiameter = num(p, 'stackDiameter')
  return [Math.max(hallWidth, w), hallDepth + (d + RECEIVER_HALL_GAP_M) + stackDiameter * 2]
}

function measured(units: number, [widthM, depthM]: Footprint): UnitLand {
  return { m2: widthM * depthM, widthM, depthM, units, method: 'full grid' }
}

/** Area of all physical units, independent of the drawing's part limit. */
export function landOf(geometry: Geometry, input: TemplateInput): UnitLand {
  if (!Number.isFinite(input.amount) || input.amount < 0) {
    throw new RangeError(`Land amount must be finite and non-negative (got ${input.amount})`)
  }
  if (!TEMPLATE_IDS.includes(geometry.template)) {
    throw new Error(`Unknown geometry template "${geometry.template}"`)
  }

  const p = geometry.params
  switch (geometry.template) {
    case 'unitGrid': {
      const units = count(input.amount, num(p, 'per'))
      return measured(units, unitGrid(p, units))
    }
    case 'tankArray': {
      const units = count(input.amount, num(p, 'per'))
      return measured(units, tankArray(p, units))
    }
    case 'turbineArray': {
      const units = count(input.amount, num(p, 'per'))
      return measured(units, turbineArray(p, units))
    }
    case 'plant':
      if (p.extra === 'receivers') {
        const units = count(input.amount, num(p, 'mwPerReceiver'))
        return measured(units, plantWithReceivers(p, input.amount, units))
      }
  }

  const { areaM2: m2, footprint: [widthM, depthM], count: units } = runTemplate(geometry, input)
  return { m2, widthM, depthM, units, method: 'as drawn' }
}
