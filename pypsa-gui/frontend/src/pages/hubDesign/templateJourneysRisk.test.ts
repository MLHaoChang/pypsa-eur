// DC COH 29: the journeys' biggest-risk check (scripts/template-journeys-risk.mjs).
// eh_site alone may show the "no shortfall" note in place of a costed risk, and
// only the whole note; every other template still needs a costed risk.
import { describe, expect, it } from 'vitest'

type Check = (templateId: string, text: string) => string | null
const load = async (): Promise<Check> =>
  (await import(/* @vite-ignore */ '../../../scripts/template-journeys-risk.mjs')).biggestRiskProblem

const NOTE = (names: string) =>
  `Results | Biggest risks | Also checked: ${names}: no shortfall, the site copes without them. | Download report`
const COSTED = 'Results | Biggest risks | 1. Grid connection · about €14,036 per year | Download'

describe('journey biggest-risk check', () => {
  it('passes a costed risk for any template', async () => {
    const check = await load()
    expect(check('eh_site', COSTED)).toBeNull()
    expect(check('eh_datacenter', COSTED)).toBeNull()
  })
  it('accepts eh_site\'s full "no shortfall" note', async () => {
    const check = await load()
    expect(check('eh_site', NOTE('Critical feeder, Critical feeder 2, Grid import'))).toBeNull()
  })
  it('fails eh_site when the note loses a feeder or the grid connection', async () => {
    const check = await load()
    expect(check('eh_site', NOTE('Critical feeder, Grid import'))).not.toBeNull()
    expect(check('eh_site', NOTE('Critical feeder 2, Grid import'))).not.toBeNull()
    expect(check('eh_site', NOTE('Critical feeder, Critical feeder 2'))).not.toBeNull()
  })
  it('fails a non-eh_site template that shows only the note', async () => {
    const check = await load()
    const note = NOTE('Critical feeder, Critical feeder 2, Grid import')
    expect(check('eh_datacenter', note)).not.toBeNull()
    expect(check('eh_microgrid', note)).not.toBeNull()
  })
})
