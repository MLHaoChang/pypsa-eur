// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, cleanup, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import type { PsseBundles } from '../api/campusElectrical'
import { CampusPsseSection } from './CampusElectricalPanel'
import { LOAD_KINDS } from './loadKinds'

const store = vi.hoisted(() => ({ currentProject: 'Hub A' as string | null, uiMode: 'expert' as 'guided' | 'expert' }))
vi.mock('../store/uiStore', () => ({
  useUIStore: Object.assign((sel: (s: { currentProject: string | null; uiMode: string }) => unknown) => sel({ currentProject: store.currentProject, uiMode: store.uiMode }), { subscribe: () => () => {} }),
}))
const api = vi.hoisted(() => ({ psse: vi.fn(), psseZip: vi.fn(), judgment: vi.fn(async () => ({ has_judgment: false })), uploadEmtResults: vi.fn(), judgeEmtPack: vi.fn() }))
vi.mock('../api/campusElectrical', async () => {
  const real = await vi.importActual<typeof import('../api/campusElectrical')>('../api/campusElectrical')
  return { ...real, campusApi: api }
})

const toCampusFile = vi.hoisted(() => vi.fn())
vi.mock('./CampusIslandSection', async () => ({
  ...(await vi.importActual<typeof import('./CampusIslandSection')>('./CampusIslandSection')), openCampusFile: toCampusFile,
}))

const listing = (over: Partial<PsseBundles> = {}): PsseBundles => ({
  has_run: true, stale: false, run_at: '2026-11-24T08:00:00+00:00', skipped: null, error: null,
  control_settings: { chosen: false, error: null, state: 'unknown', intent: null, outcome: null, sheet_ok: null,
    sheet_flag_count: null, chosen_at: null, job_id: null, status_counts: {}, files: [] },
  bundles: [{ name: 'case_p2030_h12', period: 2030, hour: 12, size: 4096,
    files: [{ name: 'case.raw', size: 2048 }, { name: 'case.dyr', size: 2048 }] }],
  ...over,
})

function renderSection() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(<QueryClientProvider client={client}><CampusPsseSection name="Hub A" /></QueryClientProvider>)
}

beforeEach(() => { vi.clearAllMocks(); store.uiMode = 'expert' })
afterEach(() => cleanup())

describe('the PSS/E case section of the grid-code results', () => {
  it('offers Download PSS/E case per bundle and saves the zip', async () => {
    api.psse.mockResolvedValue(listing())
    api.psseZip.mockResolvedValue({ blob: new Blob(['PK']), stale: false })
    URL.createObjectURL = vi.fn(() => 'blob:x')
    URL.revokeObjectURL = vi.fn()
    const saved: string[] = []
    const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) { saved.push(this.download) })
    renderSection()
    await userEvent.click(await screen.findByRole('button', { name: /^Download PSS\/E case/ }))
    await waitFor(() => expect(api.psseZip).toHaveBeenCalledWith('Hub A', 'case_p2030_h12'))
    expect(saved).toEqual(['case_p2030_h12_psse.zip'])
    click.mockRestore()
    expect(screen.queryByTestId('psse-stale')).toBeNull()
    expect(screen.getByText(/Period 2030 · hour 12/)).toBeTruthy()
    expect(screen.getByText(/From the run of 2026-11-24 08:00 UTC/)).toBeTruthy()
  })

  it('says how many failing hours have no case, and nothing when none is left out', async () => {
    api.psse.mockResolvedValue(listing({ hours_note: '2 more hours fail the frequency check. There are no files for them, because files are made for the critical hours only.' }))
    renderSection()
    expect((await screen.findByTestId('psse-hours-note')).textContent).toMatch(/^2 more hours fail/)
    cleanup()
    api.psse.mockResolvedValue(listing({ hours_note: null }))
    renderSection()
    await screen.findByTestId('psse-bundle-case_p2030_h12')
    expect(screen.queryByTestId('psse-hours-note')).toBeNull()
  })

  it('says on the page why a case is not corrected and what the installed equipment is short of', async () => {
    const [one] = listing().bundles
    const hour = (h: number, reactive: PsseBundles['bundles'][number]['reactive']) =>
      ({ ...one, name: `case_p2030_h${h}`, hour: h, shunts: 'none', reactive }) as const
    const after = (mvar: number) => ({ state: 'after', text: '', not_installed_mvar: mvar }) as const
    const before = (why: string) => ({ state: 'before', text: '', why }) as const
    const shown = async (bundles: PsseBundles['bundles'], id: string) => {
      cleanup()
      api.psse.mockResolvedValue(listing({ bundles }))
      renderSection()
      return (await screen.findByTestId(id)).textContent
    }
    const uncovered = "The study's reactive check does not cover this hour. Run the study again."
    const unsolved = "The study's reactive check found no solution for this hour."
    expect(await shown([hour(1, before(unsolved)), hour(2, before(uncovered)), hour(3, before(unsolved))], 'psse-uncorrected'))
      .toContain(`correction. Period 2030 · hour 1, Period 2030 · hour 3: ${unsolved} Period 2030 · hour 2: ${uncovered}`)
    expect(screen.queryByTestId('psse-shortfall')).toBeNull()

    expect(await shown([hour(12, after(0)), hour(13, after(3.25))], 'psse-shortfall'))
      .toBe('In Period 2030 · hour 13 the installed equipment is 3.25 Mvar (capacitive) short of the required range. The case holds only what is installed.')
    expect(screen.getByTestId('psse-corrected')).toBeTruthy()
    expect(await shown([1, -9, 2, 3, 4, 5, 6].map((mvar, h) => hour(h, after(mvar))), 'psse-shortfall'))
      .toBe('In 7 cases the installed equipment is short of the required range: Period 2030 · hour 1 (9 Mvar inductive), Period 2030 · hour 6 (6 Mvar capacitive), Period 2030 · hour 5 (5 Mvar capacitive), Period 2030 · hour 4 (4 Mvar capacitive), Period 2030 · hour 3 (3 Mvar capacitive) and 2 more. These cases hold only what is installed.')
    await shown([hour(12, after(0))], 'psse-corrected')
    expect(screen.queryByTestId('psse-shortfall')).toBeNull()
    expect(screen.queryByTestId('psse-filter')).toBeNull()

    const filters = [{ name: 'F1', bus: 'MV', q_mvar: 10 }, { name: 'F2', bus: 'MV', q_mvar: 2.25 }]
    expect(await shown([hour(12, { ...after(0), filters }), hour(13, { ...after(0), filters })], 'psse-filter'))
      .toBe("The harmonic filter comes on top of the hour in each case: F1 at MV (10 Mvar), F2 at MV (2.25 Mvar). The study's reactive check does not count it, so the exchange at the connection point differs from the study's results.")
  })

  it.each(['guided', 'expert'] as const)('says beside the download whether the hour is before or after reactive correction (%s)', async mode => {
    store.uiMode = mode
    const [one] = listing().bundles
    const other = { ...one, name: 'case_p2030_h13', hour: 13 }
    const after = { state: 'after', text: '' } as const, before = { state: 'before', text: '', why: "The study's reactive check found no solution for this hour." } as const
    const shown = async (bundles: PsseBundles['bundles'], id: string) => {
      cleanup()
      api.psse.mockResolvedValue(listing({ bundles }))
      renderSection()
      return (await screen.findByTestId(id)).textContent
    }
    const rest = "the converters give no reactive power. Voltages and reactive power in the case can therefore differ from the study's results with the correction."
    const off = 'the capacitor banks and shunt reactors are switched off, and '
    const written = { ...one, shunts: 'written' } as const, none = { ...one, shunts: 'none' } as const
    // a case from before the app kept the corrected hour
    expect(await shown([written], 'psse-uncorrected')).toBe(`Each case holds its hour before reactive correction: ${off}${rest} Run the study again to get the corrected hour.`)
    expect(await shown([none], 'psse-uncorrected')).toBe(`Each case holds its hour before reactive correction: ${rest} Run the study again to get the corrected hour.`)
    expect(await shown([{ ...none, reactive: before }], 'psse-uncorrected')).toBe(`Each case holds its hour before reactive correction: ${rest} ${before.why}`)
    expect(await shown([{ ...written, reactive: after }], 'psse-corrected')).toBe("Each case holds its hour after reactive correction: the steps of the capacitor banks and shunt reactors, and the converters' reactive power are those of the study's reactive check. The README names the values.")
    expect(screen.queryByTestId('psse-uncorrected')).toBeNull()
    expect(await shown([{ ...none, reactive: after }], 'psse-corrected')).toBe("Each case holds its hour after reactive correction: the converters' reactive power is that of the study's reactive check. The README names the values.")
    expect(await shown([{ ...written, reactive: after }, { ...other, shunts: 'written', reactive: before }], 'psse-uncorrected'))
      .toBe(`Before reactive correction: Period 2030 · hour 13. In a case like this ${off}${rest} ${before.why}`)
    expect(await shown([{ ...one, shunts: 'unknown' }], 'psse-shunts-unknown')).toBe('A file of this run cannot be read, so a case may leave out capacitor banks and shunt reactors. Run the study again in the Grid study panel.')
    expect(screen.queryByTestId('psse-uncorrected')).toBeNull()
    expect(screen.queryByTestId('psse-old-loads')).toBeNull()
    cleanup()
    api.psse.mockResolvedValue(listing({ bundles: [] }))
    renderSection()
    await screen.findByTestId('psse-skipped')
    expect(screen.queryByTestId('psse-uncorrected')).toBeNull()
    expect(screen.queryByTestId('psse-corrected')).toBeNull()
  })

  it('says a bundle from a run older than the last edit is stale', async () => {
    api.psse.mockResolvedValue(listing({ stale: true }))
    renderSection()
    expect((await screen.findByTestId('psse-stale')).textContent).toMatch(/out of date/)
  })

  it('has no button and names what to run when there is no run', async () => {
    api.psse.mockResolvedValue(listing({ has_run: false, bundles: [], run_at: null }))
    renderSection()
    expect((await screen.findByTestId('psse-none')).textContent).toMatch(/Run the study in the Grid study panel/)
    expect(screen.queryByRole('button', { name: /^Download PSS\/E case/ })).toBeNull()
  })

  it('shows why a run wrote none, in place of the button', async () => {
    api.psse.mockResolvedValue(listing({ bundles: [], skipped: 'no island critical hours in this run' }))
    renderSection()
    expect((await screen.findByTestId('psse-skipped')).textContent).toMatch(/no island critical hours/)
    expect(screen.queryByRole('button', { name: /^Download PSS\/E case/ })).toBeNull()
  })

  it('shows a write error in place of the button', async () => {
    api.psse.mockResolvedValue(listing({ bundles: [], error: 'disk full' }))
    renderSection()
    const text = (await screen.findByTestId('psse-write-error')).textContent
    expect(text).toMatch(/could not write the PSS\/E cases/)
    expect(text).not.toMatch(/disk full/)               // the raw error stays out of the screen
    expect(screen.queryByRole('button', { name: /^Download PSS\/E case/ })).toBeNull()
  })

  it('says when the download fails', async () => {
    api.psse.mockResolvedValue(listing())
    api.psseZip.mockRejectedValue(new Error('network down'))
    renderSection()
    await userEvent.click(await screen.findByRole('button', { name: /^Download PSS\/E case/ }))
    const text = (await screen.findByTestId('psse-download-error')).textContent
    expect(text).toBe('The PSS/E case could not be downloaded. Try again.')
    expect(text).not.toMatch(/network down/)               // the raw request text stays off the screen
  })

  it('says in plain words when the list cannot be loaded', async () => {
    api.psse.mockRejectedValue(new Error('Request failed with status code 500'))
    renderSection()
    const text = (await screen.findByTestId('psse-error')).textContent
    expect(text).toBe('The PSS/E cases could not be loaded. Reload the page to try again.')
    expect(text).not.toMatch(/status code/)
  })
})

// DC 48: the per-unit model assignment of each case.
const ROWS = [
  { unit_id: 'GRID', kind: 'grid', records: 'GENCLS', status: 'modelled', note: 'infinite bus (H = 0) until the islanding trip' },
  { unit_id: 'GT1', kind: 'genset', records: 'GENROU GGOV1 ESST4B IEEEST', status: 'placeholder', note: 'typical or assumed values: ESST4B 12, GGOV1 31 (see Drafted values)' },
  { unit_id: 'BESS1', kind: 'bess', records: '', status: 'pending', note: 'REGFM_A1: parameters by name in gfm_models.csv, record pending (no layout)' },
  { unit_id: 'SC1', kind: 'compensator', records: '', status: 'missing', note: 'a STATCOM: no dynamic model is drafted for it' },
  { unit_id: 'LOAD1', kind: 'load', records: '', status: 'pending', note: 'DC load model (constant-power electronic share): parameters by name in dc_load_models.csv, record pending (no public layout); the load is static in the .raw' },
  { unit_id: 'X1', kind: 'new_kind', records: '', status: 'someday', note: 'something new' },
]
const withRows = (assignment: unknown) => listing({ bundles: [{ name: 'case_p2030_h12', period: 2030, hour: 12, size: 1,
  files: [{ name: 'case.raw', size: 1 }], assignment: assignment as never }] })

describe('the model assignment of a PSS/E case (DC 48)', () => {
  it('words a combined-cycle steam turbine row from the engine note (GK A D4)', async () => {
    api.psse.mockResolvedValue(withRows([{ unit_id: 'GEN1_ST', kind: 'genset', records: 'GENSAL TGOV1 SEXS', status: 'placeholder',
      note: 'steam turbine of combined-cycle GEN1; GENSAL for a round-rotor GENROU (assumed); typical or assumed values: GENSAL 12, TGOV1 7 (see Drafted values)' }]))
    renderSection()
    await screen.findByTestId('model-assignment-expert')
    expect(screen.getByTestId('model-assignment-row-GEN1_ST').textContent).toMatch(
      /^GEN1_STgensetGENSAL TGOV1 SEXSAssumed valuesThe steam turbine of GEN1 is modelled as a machine of its own\. It follows GEN1 with a delay and uses an assumed machine model\. Assumed values in GENSAL \(12\) and TGOV1 \(7\)\. The README lists each one\.$/)
    expect(document.body.textContent).not.toContain('cannot word yet')
  })
  it('names a genset written without a governor as that, and says why', async () => {
    const note = 'no governor: the one this tool drafts is unstable at 2 times the engine\'s delay at an inertia of 0.4 s, at full load, alone on the island. Ask the supplier for the governor\'s data; typical or assumed values: GENSAL 8, SEXS 6 (see Drafted values)'
    const rows = [{ unit_id: 'GEN1', kind: 'genset', records: 'GENSAL SEXS', status: 'missing', note }, ROWS[3]]
    api.psse.mockResolvedValue(withRows(rows))
    renderSection()
    expect((await screen.findByTestId('model-assignment-row-GEN1')).textContent).toBe(
      'GEN1gensetGENSAL SEXSNo governorThe governor that the app can draft is unstable at 2 times the engine\'s delay at an inertia of 0.4 s, so none is written. Ask the supplier for the governor’s data. Assumed values in GENSAL (8) and SEXS (6). The README lists each one.')
    expect(screen.getByTestId('model-assignment-expert').querySelector('summary')!.textContent).toBe(
      'Model assignment · 2 units: 1 with no governor, 1 with no model')
    expect(screen.getByTestId('model-assignment-key').textContent).toContain('No governorthe machine is written, but its engine keeps a constant power')
    cleanup()
    store.uiMode = 'guided'
    renderSection()
    expect((await screen.findByTestId('model-assignment-group-no_governor')).textContent).toBe('No governorGEN1')
  })
  it.each([
    [{ no_governor: ['GEN1'] }, 'This case is incomplete. It has no governor for “GEN1”, so that engine’s power stays constant. Don’t use a frequency from its island runs, even if it looks plausible. Ask the supplier for the governor’s data and add it to the .dyr file for your PSS/E version.'],
    [{ no_dynamics: ['GEN2', 'GEN3'] }, 'This case is incomplete. It has no dynamic model for “GEN2” and “GEN3”, because the campus file gives no island data for them. Don’t use a frequency from its island runs, even if it looks plausible. Add the island data in the campus file, then run the study again.'],
    [{ no_governor: ['A', 'B', 'C', 'D', 'E', 'F', 'G'], no_dynamics: ['H'] }, 'This case is incomplete. It has no governor for “A”, “B”, “C”, “D”, “E” and 2 more, so the power of those engines stays constant. It has no dynamic model for “H”, because the campus file gives no island data for it. Don’t use a frequency from its island runs, even if it looks plausible. Ask the supplier for the governor’s data and add it to the .dyr file for your PSS/E version. Add the island data in the campus file, then run the study again.'],
  ])('says beside the download that a case is incomplete (%#)', async (incomplete, text) => {
    api.psse.mockResolvedValue(listing({ bundles: [{ ...listing().bundles[0], incomplete }] }))
    renderSection()
    expect((await screen.findByTestId('psse-incomplete-case_p2030_h12')).textContent).toBe(text)
    cleanup()
    api.psse.mockResolvedValue(listing({ bundles: [{ ...listing().bundles[0], incomplete: null }] }))
    renderSection()
    await screen.findByTestId('psse-bundle-case_p2030_h12')
    expect(screen.queryByTestId('psse-incomplete-case_p2030_h12')).toBeNull()
  })
  it('says once above the list what every case lacks, and beside a case only where they differ', async () => {
    const one = listing().bundles[0], gap = { no_governor: ['GEN1'] }
    const cases = (second: object | null) => listing({ bundles: [{ ...one, incomplete: gap }, { ...one, name: 'case_p2030_h13', hour: 13, incomplete: second }] })
    api.psse.mockResolvedValue(cases({ ...gap }))
    renderSection()
    expect((await screen.findByTestId('psse-incomplete')).textContent).toBe('These cases are incomplete. They have no governor for “GEN1”, so that engine’s power stays constant. Don’t use a frequency from their island runs, even if it looks plausible. Ask the supplier for the governor’s data and add it to the .dyr file for your PSS/E version, in each case.')
    expect(screen.queryByTestId(/^psse-incomplete-/)).toBeNull()
    cleanup()
    api.psse.mockResolvedValue(cases(null))
    renderSection()
    expect((await screen.findByTestId('psse-incomplete-case_p2030_h12')).textContent).toMatch(/^This case is incomplete/)
    expect(screen.queryByTestId('psse-incomplete')).toBeNull()
    expect(screen.queryByTestId('psse-incomplete-case_p2030_h13')).toBeNull()
  })
  it('Expert lists every unit in words, an unknown status or note through one fallback', async () => {
    api.psse.mockResolvedValue(withRows(ROWS))
    renderSection()
    const table = await screen.findByTestId('model-assignment-expert')
    expect(table.querySelector('summary')!.textContent).toBe(
      'Model assignment · 6 units: 1 modelled, 1 with assumed values, 2 not written yet, 1 with no model, 1 with an unknown status')
    expect(screen.getByTestId('model-assignment-row-GRID').textContent).toMatch(/^Grid connectiongridGENCLSModelledThe grid is an infinite source/)
    expect(screen.getByTestId('model-assignment-row-GT1').textContent).toMatch(/GENROU GGOV1 ESST4B IEEESTAssumed valuesAssumed values in ESST4B \(12\) and GGOV1 \(31\)\. The README lists each one\./)
    expect(screen.getByTestId('model-assignment-row-BESS1').textContent).toBe('BESS1battery—Not written yetIts REGFM_A1 parameters are in gfm_models.csv. The record waits for a public PSS/E layout.')
    expect(screen.getByTestId('model-assignment-row-SC1').textContent).toMatch(/No modelNo dynamic model is drafted for a STATCOM\./)
    expect(screen.getByTestId('model-assignment-row-LOAD1').textContent).toBe('LOAD1load—Not written yetIts DC load parameters are in dc_load_models.csv. No DC load model has a public PSS/E layout yet, so the load stays static in the .raw.')
    expect(screen.getByTestId('model-assignment-row-X1').textContent).toBe('X1new kind—UnknownThe study gave a note this view cannot word yet.')
    const text = document.body.textContent!
    for (const raw of ['someday', 'placeholder', 'pending', 'something new', 'infinite bus']) expect(text).not.toContain(raw)
    expect(screen.getByTestId('model-assignment-key').textContent).toMatch(/Key:.*Modelled.*Assumed values.*Not written yet.*No model.*Unknownthe study gave a status this view cannot word yet/)
    expect(screen.queryByTestId('model-assignment-guided')).toBeNull()
    // the grid's own equivalent is not a campus unit: nothing campus-side is fully sourced
    expect(screen.getByTestId('model-assignment-honest').textContent).toMatch(/No campus unit has a model with every value sourced/)
  })

  it('Guided groups the units under the same status words', async () => {
    store.uiMode = 'guided'
    api.psse.mockResolvedValue(withRows([...ROWS, { ...ROWS[1], unit_id: 'GT2' }, { ...ROWS[1], unit_id: 'PV1', kind: 'pv' }]))
    renderSection()
    await screen.findByTestId('model-assignment-guided')
    expect(screen.getByTestId('model-assignment-group-modelled').textContent).toBe('ModelledGrid connection')
    expect(screen.getByTestId('model-assignment-group-placeholder').textContent).toBe('Assumed valuesGT1, GT2 and PV1')
    expect(screen.getByTestId('model-assignment-group-pending').textContent).toBe('Not written yetBESS1 and LOAD1')
    expect(screen.getByTestId('model-assignment-group-missing').textContent).toBe('No modelSC1')
    expect(screen.getByTestId('model-assignment-group-unknown').textContent).toBe('UnknownX1')
    expect(screen.getByTestId('model-assignment-key')).toBeTruthy()
    expect(screen.queryByTestId('model-assignment-expert')).toBeNull()
    expect(screen.getByTestId('model-assignment-honest')).toBeTruthy()
  })

  // Package G, G2: the load model by load kind.
  const DIP = 'The case does not show how it rides through a voltage dip.'
  const load = (unit_id: string, kind: string | null) => ({ unit_id, kind: 'load', records: '', status: 'missing', load_kind: kind, kind_source: kind && 'user',
    note: 'worded by the study' })  // the screen reads the fields, never the note

  it.each(Object.entries(LOAD_KINDS).filter(([k]) => k !== 'it'))('Expert words a %s load without a model as a static load', async (kind, w) => {
    api.psse.mockResolvedValue(withRows([load('L1', kind)]))
    renderSection()
    expect((await screen.findByTestId('model-assignment-row-L1')).textContent).toBe(
      `L1load—Static load${w.note} The app has no load model for this kind yet, so the load stays static in the .raw. ${DIP}`)
    expect(screen.queryByTestId('model-assignment-not-stated')).toBeNull()
  })

  it('has a word for every load kind of the engine, and no other', () => {
    const py = readFileSync(resolve(process.cwd(), '../../gridspine/ingest/campus.py'), 'utf8')
    const kinds = [.../^LOAD_KINDS = \(([^)]*)\)/m.exec(py)![1].matchAll(/"(\w+)"/g)].map(m => m[1])
    expect(kinds.length).toBeGreaterThan(0)
    expect(Object.keys(LOAD_KINDS)).toEqual(kinds)
  })

  it('keeps a static load apart from a unit without a model', async () => {
    api.psse.mockResolvedValue(withRows([ROWS[3], ROWS[4], load('COOL', 'cooling')]))
    renderSection()
    const table = await screen.findByTestId('model-assignment-expert')
    expect(table.querySelector('summary')!.textContent).toBe('Model assignment · 3 units: 1 not written yet, 1 kept static, 1 with no model')
    expect(screen.getByTestId('model-assignment-key').textContent).toContain('Static loada constant load, with no dynamic model')
  })

  it('keeps "No model" for an IT load without a model, and for a load whose kind the case does not give', async () => {
    const { load_kind: _k, kind_source: _s, ...bare } = load('OLD', null)
    api.psse.mockResolvedValue(withRows([load('HALL', 'it'), bare, load('NEW', 'a_later_kind')]))
    renderSection()
    expect((await screen.findByTestId('model-assignment-row-HALL')).textContent).toContain('No model')
    expect(screen.getByTestId('model-assignment-row-OLD').textContent).toContain('No model')
    expect(screen.getByTestId('model-assignment-row-NEW').textContent).toBe(
      `NEWload—Static loadThe app has no load model for this kind yet, so the load stays static in the .raw. ${DIP}`)
    expect(screen.queryByTestId('model-assignment-not-stated')).toBeNull()
  })

  it.each(['guided', 'expert'] as const)('names the loads of no stated kind and links the campus file (%s)', async mode => {
    store.uiMode = mode
    const said = async (n: number) => {
      cleanup()
      api.psse.mockResolvedValue(withRows([load('EL', 'electrolysis'), ...Array.from({ length: n }, (_, i) => load(`L${i + 1}`, null))]))
      renderSection()
      return (await screen.findByTestId('model-assignment-not-stated')).textContent
    }
    expect(await said(1)).toBe('The load kind of L1 is not stated, so it is kept as a static load. Choose it in the campus file, then run the study again. Campus file ›')
    if (mode === 'expert') expect(screen.getByTestId('model-assignment-row-L1').textContent).toBe(`L1load—Static loadIts load kind is not stated, so it stays static in the .raw. ${DIP}`)
    expect(await said(2)).toMatch(/^The load kinds of L1 and L2 are not stated, so they are kept as static loads\. Choose them in the campus file/)
    expect(await said(5)).toMatch(/of L1, L2, L3, L4 and L5 are not stated/)
    expect(await said(6)).toMatch(/of L1, L2, L3, L4, L5 and 1 more are not stated/)
    await userEvent.click(screen.getByRole('button', { name: 'Campus file ›' }))
    expect(toCampusFile).toHaveBeenCalledOnce()
  })

  it.each(['guided', 'expert'] as const)('keeps a kind the user left open and one the project contradicts apart (%s)', async mode => {
    store.uiMode = mode
    const moved = (id: string) => ({ ...load(id, null), kind_source: 'template', contradicts: { campus_file: 'it', site_facts: 'cooling' } })
    api.psse.mockResolvedValue(withRows([load('ASK', null), { ...load('OPEN', null), kind_source: 'user' }, moved('M1')]))
    renderSection()
    expect((await screen.findByTestId('model-assignment-not-stated')).textContent).toMatch(/^The load kind of ASK is not stated/)
    expect(screen.getByTestId('model-assignment-contradicts').textContent).toBe('The campus file and the project give different load kinds for M1, so it is kept as a static load. Choose its kind in the campus file, then run the study again. Campus file ›')
    const [first] = [...document.querySelectorAll('[data-testid^="model-assignment-"]')].filter(e => /not-stated|contradicts/.test(e.getAttribute('data-testid')!))
    expect(first.getAttribute('data-testid')).toBe('model-assignment-contradicts')
    if (mode === 'expert') {
      expect(screen.getByTestId('model-assignment-row-OPEN').textContent).toBe(`OPENload—Static loadIts load kind is set to “Not stated”, so it stays static in the .raw. ${DIP}`)
      expect(screen.getByTestId('model-assignment-row-M1').textContent).toBe(`M1load—Static loadThe campus file says IT, but the project now says Cooling. Neither is used, so the load stays static in the .raw. ${DIP}`)
    }
    cleanup()
    api.psse.mockResolvedValue(withRows([moved('M1'), moved('M2')]))
    renderSection()
    expect((await screen.findByTestId('model-assignment-contradicts')).textContent).toMatch(/for M1 and M2, so they are kept as static loads\. Choose their kinds in/)
    expect(screen.queryByTestId('model-assignment-not-stated')).toBeNull()
  })

  it('says that the assumed electronic share is a whole data centre’s', async () => {
    const it48 = { unit_id: 'HALL', kind: 'load', records: '', status: 'pending', load_kind: 'it', kind_source: 'user',
      note: 'DC load model (constant-power electronic share): parameters by name in dc_load_models.csv, record pending (x); the load is static in the .raw', assumed_fel: 0.9 }
    api.psse.mockResolvedValue(withRows([it48]))
    renderSection()
    expect((await screen.findByTestId('model-assignment-row-HALL')).textContent).toMatch(/^HALL.*Its DC load parameters are in dc_load_models\.csv\. .* The electronic share of 0\.90 is assumed for a whole data centre, fans included\. If cooling is a load of its own here, part of it is counted twice\.$/)
  })

  it('says that an older case leaves out the banks, alone or beside its load parameters, and not that they are switched off', async () => {
    const bundle = (name: string, kinds: boolean | null) => ({ ...(withRows(ROWS).bundles[0]), name, load_kinds_known: kinds, shunts: 'left_out' as const })
    const again = 'Run the study again in the Grid study panel to correct '
    for (const [bundles, text] of [
      [[bundle('a', true)], `This case was written before an app update. It leaves out the campus’s capacitor banks and shunt reactors. ${again}it.`],
      [[bundle('a', false)], `This case was written before an app update. It gives every load data-centre load parameters, also a load that is not IT. It also leaves out the campus’s capacitor banks and shunt reactors. ${again}it.`],
      [[bundle('a', false), bundle('b', false)], `These cases were written before an app update. They give every load data-centre load parameters, also a load that is not IT. They also leave out the campus’s capacitor banks and shunt reactors. ${again}them.`],
    ] as const) {
      api.psse.mockResolvedValue(listing({ bundles: [...bundles] }))
      renderSection()
      expect((await screen.findByTestId('psse-old-loads')).textContent).toBe(text)
      expect(screen.queryByTestId('psse-uncorrected')).toBeNull()
      cleanup()
    }
  })

  it('says once that older cases give every load data-centre parameters', async () => {
    const bundle = (name: string, known: boolean | null) => ({ ...(withRows(ROWS).bundles[0]), name, load_kinds_known: known })
    api.psse.mockResolvedValue(listing({ bundles: [bundle('a', false)] }))
    renderSection()
    expect((await screen.findByTestId('psse-old-loads')).textContent).toBe('This case was written before an app update. It gives every load data-centre load parameters, also a load that is not IT. Run the study again in the Grid study panel to correct it.')
    cleanup()
    api.psse.mockResolvedValue(listing({ bundles: [bundle('a', false), bundle('b', false)] }))
    renderSection()
    expect((await screen.findAllByTestId('psse-old-loads')).map(e => e.textContent)).toEqual(['These cases were written before an app update. They give every load data-centre load parameters, also a load that is not IT. Run the study again in the Grid study panel to correct them.'])
    for (const known of [true, null]) {
      cleanup()
      api.psse.mockResolvedValue(listing({ bundles: [bundle('a', known)] }))
      renderSection()
      await screen.findByTestId('psse-bundle-a')
      expect(screen.queryByTestId('psse-old-loads')).toBeNull()
    }
  })

  it('drops the no-sourced-unit line once a campus unit is modelled, and a note that repeats the status', async () => {
    api.psse.mockResolvedValue(withRows([ROWS[0], { unit_id: 'GT2', kind: 'genset', records: 'GENROU', status: 'modelled', note: 'every value sourced' }]))
    renderSection()
    await screen.findByTestId('model-assignment-expert')
    expect(screen.queryByTestId('model-assignment-honest')).toBeNull()
    expect(screen.getByTestId('model-assignment-row-GT2').textContent).toBe('GT2gensetGENROUModelled—')
  })

  it('says a case from an older run has no list, and shows nothing when the field is absent', async () => {
    api.psse.mockResolvedValue(withRows(null))
    renderSection()
    expect((await screen.findByTestId('model-assignment-none')).textContent).toMatch(/older run\. Run the study again in the Grid study panel/)
    cleanup()
    api.psse.mockResolvedValue(listing())
    renderSection()
    await screen.findByTestId('psse-bundle-case_p2030_h12')
    expect(screen.queryByTestId('model-assignment-none')).toBeNull()
    expect(screen.queryByTestId('model-assignment-expert')).toBeNull()
  })
})
