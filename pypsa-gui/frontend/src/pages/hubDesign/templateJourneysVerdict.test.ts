// ASSUMED-RANGE-1: the journeys' verdict check (scripts/template-journeys-verdict.mjs). Six templates have a verdict
// that rests on assumed failure data; each may show its own sentence only, and every other template hours per year.
import { describe, expect, it } from 'vitest'

type Check = (templateId: string, verdict: string) => string | null
const load = async (): Promise<Check> =>
  (await import('../../../scripts/template-journeys-verdict.mjs')).verdictProblem

const UNITS = ', if the 10 MW of “genset_1” is one unit and the 36.67 MW of “genset_new” are 4 units: 3 × 10 MW and 1 × 6.667 MW (assumed)'
const MISSED = (mean: string, good: string, bad: string, end = '') =>
  `Reliability goal not reached, even in the good case of the assumed failure data. Shortfall: ${mean} h a year (${good} in the good case, ${bad} in the bad case)${end}.`
const DC = (mean: string, good: string, bad: string) => MISSED(mean, good, bad, `, for a goal of 3 h a year${UNITS}`)
const CONCENTRATOR = (good: string) =>
  `Reliability goal not reached, even in the good case of the assumed failure data. Shortfall: ${good} h a year even in the good case, in the 2027 period, for a goal of 3 h a year.`
const SITE = (good: string, bad: string) =>
  `Reliability goal not decided. The app could not tell which machine decides. Enter the failure rates and repair times you know. Shortfall: ${good} h a year in the good case, ${bad} in the bad case, in the 2035 period, for a goal of 3 h a year${UNITS}.`
const FEEDER = 'Reliability goal not decided. It depends on “hospital_feeder”: in the good case the goal is reached, in the bad case it is not reached. Enter its failure rate and repair time.'
const STAGED_MICROGRID = `${FEEDER} That alone may not settle it. Shortfall: 1.9 h a year in the good case, 9.1 in the bad case, in the 2035 period, for a goal of 3 h a year${UNITS}.`
const MICROGRID = `${FEEDER} That alone may not settle it. Shortfall: 1.9 h a year in the good case, 7 in the bad case, for a goal of 3 h a year${UNITS}.`

describe('journey verdict check', () => {
  it('passes the data centre with its own sentence', async () => {
    const check = await load()
    expect(check('eh_datacenter', DC('93.7', '18.1', '93.7'))).toBeNull()
    expect(check('eh_datacenter', MISSED('93.7', '18.1', '93.7', ', for a goal of 3 h a year'))).not.toBeNull()
    expect(check('eh_datacenter_staged', MISSED('105', '18.1', '105', `, in the 2030 period, for a goal of 3 h a year${UNITS}`))).toBeNull()
  })
  it('passes the open verdicts only with the goal between the two cases', async () => {
    const check = await load()
    expect(check('eh_site', SITE('0.1', '17.6'))).toBeNull()
    expect(check('eh_site', SITE('3.1', '17.6'))).not.toBeNull()
    expect(check('eh_site', SITE('0.1', '3'))).not.toBeNull()
    expect(check('eh_microgrid', MICROGRID)).toBeNull()
    expect(check('eh_microgrid_staged', STAGED_MICROGRID)).toBeNull()
    expect(check('eh_microgrid', MICROGRID.replace('hospital_feeder', 'diesel_1'))).not.toBeNull()
  })
  it('wants the period of a staged plan, and none elsewhere', async () => {
    const check = await load()
    expect(check('eh_microgrid_staged', STAGED_MICROGRID.replace(', in the 2035 period', ''))).not.toBeNull()
    expect(check('eh_concentrator_staged', CONCENTRATOR('11.1').replace(', in the 2027 period', ''))).not.toBeNull()
    expect(check('eh_datacenter', DC('93.7', '18.1', '93.7').replace(', for a goal', ', in the 2030 period, for a goal'))).not.toBeNull()
  })
  it('fails hours that do not fit the sentence', async () => {
    const check = await load()
    expect(check('eh_concentrator_staged', CONCENTRATOR('11.1'))).toBeNull()
    expect(check('eh_concentrator_staged', CONCENTRATOR('2.9'))).not.toBeNull()
    expect(check('eh_datacenter', DC('93.7', '3', '93.7'))).not.toBeNull()
    expect(check('eh_datacenter', DC('17', '18.1', '93.7'))).not.toBeNull()
    expect(check('eh_datacenter', DC('95', '18.1', '93.7'))).not.toBeNull()
  })
  it('fails the sentence with anything changed, before it or after it', async () => {
    const check = await load()
    const said = DC('93.7', '18.1', '93.7')
    expect(check('eh_datacenter', said.replace('goal of 3', 'goal of 4'))).not.toBeNull()
    expect(check('eh_datacenter', `${said} More.`)).not.toBeNull()
    expect(check('eh_datacenter', `Reliability goal reached. ${said}`)).not.toBeNull()
  })
  it('fails the sentence of another template, and the old form on these six', async () => {
    const check = await load()
    expect(check('eh_site', CONCENTRATOR('11.1'))).not.toBeNull()
    expect(check('eh_h2_hub', CONCENTRATOR('11.1'))).not.toBeNull()
    expect(check('eh_datacenter', 'Reliability goal reached: 1.2 h/yr')).not.toBeNull()
    expect(check('eh_microgrid', 'Reliability goal reached: 1.2 h/yr')).not.toBeNull()
  })
  it('keeps the check of every other template', async () => {
    const check = await load()
    expect(check('eh_ammonia_staged', 'Reliability goal reached: 1.2 h/yr')).toBeNull()
    expect(check('eh_h2_hub', 'No reliability goal set')).toBeNull()
    expect(check('eh_h2_hub', 'Reliability goal reached')).not.toBeNull()
  })
})
