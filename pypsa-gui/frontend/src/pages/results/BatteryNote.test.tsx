// BATTERY-RELIEF-2: how a reliability result counts the batteries, and the way to the field that settles it.
import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { openParameter } from '../../catalogue/openParameter'
import type { BatteryResult, BatteryUse } from '../../api/simulation'
import { useUIStore } from '../../store/uiStore'
import { BatteryLine, BatteryNote, uncountedBatteries } from './BatteryNote'

vi.mock('../../catalogue/openParameter', () => ({ openParameter: vi.fn() }))

const RULE = ['When a unit has failed, a battery counts only through a control.', 'The site can run on its own.']
const use = (over: Partial<BatteryUse> = {}): BatteryUse => ({
  battery: 'bess_1', use: 'held', code: 'no_control_stated', reason: 'No automatic control is stated for “bess_1”.',
  missing: [], component: 'StorageUnit', ...over })
const result = (over: Partial<BatteryResult> = {}): BatteryResult => {
  const uses = over.uses ?? [use()]
  return { uses, rule_notes: 2, notes: [...RULE, ...uses.map(u => u.reason ?? '')], ...over }
}
const show = (batteries: unknown, props: { perYear?: boolean } = {}) =>
  render(<BatteryNote batteries={batteries as BatteryResult} unit="h/yr" {...props} />)

afterEach(() => { cleanup(); vi.clearAllMocks(); useUIStore.setState({ uiMode: 'expert' }) })

describe('BatteryNote', () => {
  it('shows the figure the other way only where the study gives one', () => {
    show(result({ beside: { id: 'battery_help', lole_hours: 1752, lole_h_per_year: 87.6 } }), { perYear: true })
    expect(screen.getByTestId('battery-beside').textContent).toBe("With the battery's help: 87.60 h/yr")
    cleanup()
    show(result())
    expect(screen.queryByTestId('battery-beside')).toBeNull()
  })

  it.each([
    ['battery_help', [use(), use({ battery: 'bess_2', reason: 'two' })], "With the batteries' help: 5.00 h/yr"],
    // A UPS serves no hours: it does not make the word plural.
    ['battery_help', [use(), use({ battery: 'ups', use: 'not_counted', code: 'ups' })], "With the battery's help: 5.00 h/yr"],
    ['without_control', [use({ use: 'controlled', code: null, reason: null })], 'Without the automatic control: 5.00 h/yr'],
  ] as const)('names the figure beside: %s', (id, uses, text) => {
    show(result({ uses: [...uses], beside: { id, lole_hours: 5 } }))
    expect(screen.getByTestId('battery-beside').textContent).toBe(text)
  })

  it.each([
    [use(), 'State a control for bess_1', 'relief_control'],
    [use({ code: 'control_incomplete', missing: ['relief_response_s'] }), 'Complete the control for bess_1', 'relief_response_s'],
    [use({ code: 'connection_not_watched', component: 'Store' }), 'Change what it watches for bess_1', 'relief_protects'],
  ])('leads from the reason to the field that settles it', async (u, name, field) => {
    show(result({ uses: [u] }))
    await userEvent.click(screen.getByRole('button', { name }))
    expect(openParameter).toHaveBeenCalledWith({ entry: { scope: u.component, model_name: field }, asset: 'bess_1' })
  })

  it('has no link where the project says there is no control, or where the class is not recorded', () => {
    show(result({ uses: [use({ code: 'no_control' })] }))
    expect(screen.queryByRole('button')).toBeNull()
    cleanup()
    show(result({ uses: [use({ component: undefined })] }))
    expect(screen.queryByRole('button')).toBeNull()
  })

  it('folds the rule and warns where the connection is not known', () => {
    show(result())
    expect(screen.getByTestId('battery-rule').textContent).toContain(RULE[0])
    cleanup()
    show(result({ uses: [use({ use: 'connection_unknown', code: 'connection_unknown' })], rule_notes: 0,
      connection_unknown: [{ cause: 'no_link', names: [] }], notes: ["The app can't tell.", 'Draw the grid connection.'] }))
    expect(screen.queryByTestId('battery-rule')).toBeNull()
    expect(screen.getByText("The app can't tell.").className).toContain('text-warn')
    expect(screen.getByText('Draw the grid connection.').className).not.toContain('text-warn')
  })

  it('names the figure where it does not stand right above', () => {
    render(<BatteryNote batteries={result({ beside: { id: 'battery_help', lole_hours: 5 } })} unit="h" figureName="Expected shortfall" />)
    expect(screen.getByTestId('battery-beside').textContent).toBe("Expected shortfall, with the battery's help: 5.00 h")
  })

  it('leads to the outage data that is missing', async () => {
    show(result({ rule_notes: 0, notes: ['It is not known.'], connection_unknown: [
      { cause: 'no_outage_data', names: ['tie', 'tie_2'] }, { cause: 'carrier_only', names: ['x'] }] }))
    expect(screen.getAllByRole('button')).toHaveLength(2)
    await userEvent.click(screen.getByRole('button', { name: 'Enter the outage data of tie_2 ›' }))
    expect(openParameter).toHaveBeenCalledWith({ entry: { scope: 'Link', model_name: 'outage_rate_value' }, asset: 'tie_2' })
  })

  it('gives the figure of the period the verdict is about in a staged plan', () => {
    const stage = { period: '2035', years: 10, lole_h_per_year: 4, lole_ci_h_per_year: [3, 5] as [number, number], verdict: 'inconclusive' }
    const beside = { id: 'battery_help' as const, lole_hours: 25, lole_h_per_year: 1, by_period: { 2030: { lole_hours: 0 }, 2035: { lole_hours: 25 } } }
    render(<BatteryNote batteries={result({ beside })} unit="h/yr" perYear stage={stage} />)
    expect(screen.getByTestId('battery-beside').textContent).toBe("With the battery's help in the 2035 period: 2.50 h/yr")
    cleanup()
    // Without that period's figure the average would stand for it, so nothing is shown.
    render(<BatteryNote batteries={result({ beside: { ...beside, by_period: undefined } })} unit="h/yr" perYear stage={stage} />)
    expect(screen.queryByTestId('battery-beside')).toBeNull()
  })

  it('says that a battery is not counted, not only that it has no control', () => {
    show(result({ uses: [use(), use({ battery: 'bess_2', code: 'no_control', reason: '“bess_2” has no automatic control.' })] }))
    expect(screen.getByText(/^Not counted: no automatic control is stated for “bess_1”\./)).toBeTruthy()
    expect(screen.getByText('Not counted: “bess_2” has no automatic control.')).toBeTruthy()
  })

  it('leads from an off-grid result to the connection card, and names links plainly, in Guided only', async () => {
    const off = result({ rule_notes: 0, uses: [use({ use: 'off_grid', code: null, reason: null })], notes: ['No grid connection found.'] })
    show(off)
    expect(screen.queryByRole('button')).toBeNull()
    cleanup()
    useUIStore.setState({ uiMode: 'guided' })
    show(off)
    await userEvent.click(screen.getByRole('button', { name: /Open Connection & grid/ }))
    expect(useUIStore.getState()).toMatchObject({ activeSection: 'connection', activeSlidePanel: 'hubDesign' })
    cleanup()
    show(result({ rule_notes: 0, notes: ['x'], connection_unknown: [{ cause: 'no_outage_data', names: ['grid_import'] }] }))
    expect(screen.getByRole('button', { name: 'Enter the outage data of Grid import ›' })).toBeTruthy()
  })

  it('shows five sentences and folds the rest', () => {
    const uses = Array.from({ length: 7 }, (_, i) => use({ battery: `b${i}`, reason: `reason ${i}` }))
    show(result({ uses }))
    expect(screen.getByText('2 more on the batteries')).toBeTruthy()
  })

  it.each([null, undefined, {}, { uses: [], notes: [] }, { uses: [null], notes: ['x'] }, { uses: [], notes: [3] }, { uses: 'x', notes: ['x'] }])(
    'a study without batteries, or with a damaged record, shows nothing: %j', damaged => {
      show(damaged)
      expect(screen.queryByTestId('battery-note')).toBeNull()
    })

  it.each([[5], [true], ['x'], [{ cause: 'no_outage_data' }], [[null]], [['x']], [[{ cause: 'no_outage_data' }]],
    [[{ cause: 'no_outage_data', names: 'poc' }]], [[{ cause: 'no_outage_data', names: [null, 3] }]]])(
    'a damaged list of unknown connections shows nothing, in both modes: %j', damaged => {
      for (const uiMode of ['expert', 'guided'] as const) {
        useUIStore.setState({ uiMode })
        show(result({ connection_unknown: damaged as never }))
        expect(screen.queryByTestId('battery-note')).toBeNull()
        cleanup()
      }
    })

  it('BatteryLine shows its sentence, or nothing', () => {
    render(<BatteryLine text="Here the batteries help." />)
    expect(screen.getByTestId('battery-line').textContent).toBe('Here the batteries help.')
    cleanup()
    render(<BatteryLine text={undefined} />)
    expect(screen.queryByTestId('battery-line')).toBeNull()
  })
})

describe('uncountedBatteries', () => {
  it('names each battery that some result does not count, and why', () => {
    const at = (...uses: BatteryUse[]) => ({ uses, notes: [] })
    expect(uncountedBatteries([at(use()), at(use(), use({ battery: 'bess_2', code: 'control_incomplete' })), null])).toEqual([
      'Not counted while a grid connection is still in use: “bess_1” and “bess_2”.'])
    expect(uncountedBatteries([at(use({ use: 'connection_unknown' }))])).toEqual([
      "Not counted after a failure, because the app can't tell which connection limits this site: “bess_1”."])
    expect(uncountedBatteries([at(...Array.from({ length: 7 }, (_, i) => use({ battery: `b${i}` })))])![0]).toMatch(/“b4” and 2 more\.$/)
    expect(uncountedBatteries([undefined, at(use({ use: 'controlled' })), at(use({ use: 'off_grid' })), { uses: [null] } as never])).toBeNull()
  })
})
