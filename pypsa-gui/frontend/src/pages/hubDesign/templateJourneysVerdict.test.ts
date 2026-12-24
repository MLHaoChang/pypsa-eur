// ASSUMED-RANGE-1: the journeys' verdict check (scripts/template-journeys-verdict.mjs). Four templates have a verdict
// that rests on assumed failure data; each may show its own sentence only, and every other template hours per year.
import { describe, expect, it } from 'vitest'

type Check = (templateId: string, verdict: string) => string | null
const load = async (): Promise<Check> =>
  (await import('../../../scripts/template-journeys-verdict.mjs')).verdictProblem

const MISSED = (hours: string) =>
  `Not reached, even in the good case of the assumed failure data. Shortfall: ${hours} h a year even in the good case, for a goal of 3 h a year.`

describe('journey verdict check', () => {
  it('passes the data centre with its own sentence', async () => {
    const check = await load()
    expect(check('eh_datacenter', MISSED('18.1'))).toBeNull()
    expect(check('eh_datacenter_staged', MISSED('26.3'))).toBeNull()
  })
  it('passes the site and the concentrator only with the goal between the two cases', async () => {
    const check = await load()
    const site = (good: string, bad: string) =>
      `Not decided. The app could not tell which machine decides. Enter the failure rates and repair times you know. Shortfall: ${good} h a year in the good case, ${bad} in the bad case, for a goal of 3 h a year.`
    const concentrator = 'Not decided. It depends on “grid_import”: in the good case the goal is reached, in the bad case it is missed. Enter its failure rate and repair time. That can settle it. Shortfall: 1.7 h a year in the good case, 8 in the bad case, for a goal of 3 h a year.'
    expect(check('eh_site', site('0.2', '10.5'))).toBeNull()
    expect(check('eh_site', site('3.1', '10.5'))).not.toBeNull()
    expect(check('eh_site', site('0.2', '3'))).not.toBeNull()
    expect(check('eh_concentrator_staged', concentrator)).toBeNull()
    expect(check('eh_concentrator_staged', concentrator.replace('grid_import', 'mill'))).not.toBeNull()
    expect(check('eh_site', concentrator)).not.toBeNull()
  })
  it('fails a shortfall that would reach the goal', async () => {
    const check = await load()
    expect(check('eh_datacenter', MISSED('2.9'))).not.toBeNull()
    expect(check('eh_datacenter', MISSED('3'))).not.toBeNull()
  })
  it('fails the sentence with anything changed, before it or after it', async () => {
    const check = await load()
    expect(check('eh_datacenter', MISSED('18.1').replace('goal of 3', 'goal of 4'))).not.toBeNull()
    expect(check('eh_datacenter', `${MISSED('18.1')} More.`)).not.toBeNull()
    expect(check('eh_datacenter', `Certified. ${MISSED('18.1')}`)).not.toBeNull()
  })
  it('fails the sentence of another template, and the old form on these four', async () => {
    const check = await load()
    expect(check('eh_site', MISSED('18.1'))).not.toBeNull()
    expect(check('eh_microgrid', MISSED('18.1'))).not.toBeNull()
    expect(check('eh_datacenter', 'Certified: 1.2 h/yr')).not.toBeNull()
  })
  it('keeps the check of every other template', async () => {
    const check = await load()
    expect(check('eh_microgrid', 'Certified: 1.2 h/yr')).toBeNull()
    expect(check('eh_h2_hub', 'No reliability goal is set')).toBeNull()
    expect(check('eh_h2_hub', 'Certified')).not.toBeNull()
  })
})
