// DC 20 (a): the intent comparison's one-line firm-power summary of a loop.
// Muted in the row's status cell, nothing when the loop carried no facts. A k
// raised by a reliability (RAM) row says so, without naming the run's id.
import type { IntentFirmPower } from '../api/intentComparison'

const lost = (k: number | null) => `${k} ${k === 1 ? 'unit' : 'units'} lost (k)`
const mw = (v: number) => v.toLocaleString('en', { minimumFractionDigits: 1, maximumFractionDigits: 1 })

export function firmPowerLine(fp: IntentFirmPower | null | undefined): string | null {
  if (!fp) return null
  const raised = fp.ram != null && !fp.ram.kept_existing && fp.ram.firm_power_k != null
  const periods = Object.values(fp.periods ?? {})
  const parts: string[] = []
  if (periods.length) {
    const k = Math.max(...periods.map(p => p.k))
    const worst = Math.min(...periods.map(p => p.margin_after_trip_mw))
    parts.push(`Firm power: ${lost(k)}`)
    parts.push(`margin after trip ${mw(worst)} MW${periods.length > 1 ? ' (worst period)' : ''}`)
  } else if (raised) {
    parts.push(`Firm power: ${lost(fp.ram!.firm_power_k)}`)
  } else {
    return null
  }
  if (raised) parts.push('k from the reliability study')
  return parts.join(' · ')
}
