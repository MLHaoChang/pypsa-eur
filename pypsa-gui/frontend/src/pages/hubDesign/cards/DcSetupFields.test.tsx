// te 04: PUE, critical share, backup mode and architecture stay editable
// after creation. Each save sends one patch to PUT .../dc-load; a refusal is
// shown with nothing changed; an edited series asks before it is replaced.
import type React from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, cleanup, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { DcBackupArchFields, DcLoadFields } from './DcSetupFields'
import DcArchitectureSection from '../../DcArchitectureSection'
import { nk } from '../../../utils/queryKeys'

const campus = vi.hoisted(() => ({ setDcLoad: vi.fn() }))
vi.mock('../../../api/campusElectrical', async () => {
  const real = await vi.importActual<typeof import('../../../api/campusElectrical')>('../../../api/campusElectrical')
  return { ...real, campusApi: campus }
})
const results = vi.hoisted(() => ({ getEhTemplate: vi.fn() }))
vi.mock('../../../api/simulation', () => ({ resultsApi: results }))
const ui = vi.hoisted(() => ({ currentProject: 'Site A' as string | null, readOnly: false }))
vi.mock('../../../store/uiStore', () => ({ useUIStore: (sel: (s: typeof ui) => unknown) => sel(ui) }))
// The PUE field links to the cooling plant (DC 13); the store mock has no subscribe for the real module.
vi.mock('../../../layout/flowNavigation', () => ({ openCoolingPlant: vi.fn(), openCoolingPlantInExpert: vi.fn() }))

const SPEC = { pue_at_design: 1.3, critical_share: 0.75, architecture: 'ac', backup: { mode: 'genset' } }
const refusal = (data: unknown) => ({ response: { status: 422, data: { detail: data } } })

function renderIt(ui_: React.ReactElement, client = new QueryClient({ defaultOptions: { queries: { retry: false } } })) {
  return render(<QueryClientProvider client={client}>{ui_}</QueryClientProvider>)
}

beforeEach(() => {
  vi.clearAllMocks()
  ui.currentProject = 'Site A'
  ui.readOnly = false
  results.getEhTemplate.mockResolvedValue({ dc_load: { spec: SPEC } })
  campus.setDcLoad.mockResolvedValue({ spec: SPEC, series_changed: true })
})
afterEach(() => cleanup())

describe('DcLoadFields', () => {
  it('shows the stored PUE and critical share and saves only what changed', async () => {
    renderIt(<DcLoadFields />)
    const pue = await screen.findByLabelText('PUE at design')
    expect((pue as HTMLInputElement).value).toBe('1.3')
    expect((screen.getByLabelText('Critical load share (%)') as HTMLInputElement).value).toBe('75')
    expect(screen.getByRole('button', { name: 'Save' }).hasAttribute('disabled')).toBe(true)
    await userEvent.clear(pue)
    await userEvent.type(pue, '1.5')
    await userEvent.click(screen.getByRole('button', { name: 'Save' }))
    await waitFor(() => expect(campus.setDcLoad).toHaveBeenCalledWith('Site A', { pue_at_design: 1.5 }))
  })

  it('refuses a PUE below 1 before sending', async () => {
    renderIt(<DcLoadFields />)
    const pue = await screen.findByLabelText('PUE at design')
    await userEvent.clear(pue)
    await userEvent.type(pue, '0.9')
    expect(screen.getByRole('button', { name: 'Save' }).hasAttribute('disabled')).toBe(true)
    expect(screen.getByTestId('dc-load-invalid').textContent).toContain('PUE at design: enter 1 or more.')
    expect(campus.setDcLoad).not.toHaveBeenCalled()
  })

  it('shows the server refusal and leaves the values as typed', async () => {
    campus.setDcLoad.mockRejectedValue(refusal({ error_kind: 'dc_load_invalid', message: 'dc_load.critical_share: the shares exceed 1', field: 'dc_load.critical_share' }))
    renderIt(<DcLoadFields />)
    const share = await screen.findByLabelText('Critical load share (%)')
    await userEvent.clear(share)
    await userEvent.type(share, '90')
    await userEvent.click(screen.getByRole('button', { name: 'Save' }))
    expect((await screen.findByTestId('dc-load-refusal')).textContent).toBe('Critical load share (%): with the other shares, it adds up to more than 100 %. Lower it.')
    expect((share as HTMLInputElement).value).toBe('90')
  })

  it('asks before replacing an edited series, then resends with overwrite_series', async () => {
    campus.setDcLoad.mockRejectedValueOnce(refusal({ error_kind: 'dc_series_edited', message: 'edited' }))
    renderIt(<DcLoadFields />)
    const pue = await screen.findByLabelText('PUE at design')
    await userEvent.clear(pue)
    await userEvent.type(pue, '1.5')
    await userEvent.click(screen.getByRole('button', { name: 'Save' }))
    await screen.findByTestId('dc-series-edited')
    await userEvent.click(screen.getByRole('button', { name: 'Replace the edited profile' }))
    await waitFor(() => expect(campus.setDcLoad).toHaveBeenLastCalledWith('Site A', { pue_at_design: 1.5, overwrite_series: true }))
  })

  it('is absent on a project without a data-centre set-up', async () => {
    results.getEhTemplate.mockResolvedValue({ id: 'eh_h2_hub' })
    renderIt(<DcLoadFields />)
    await waitFor(() => expect(results.getEhTemplate).toHaveBeenCalled())
    expect(screen.queryByTestId('dc-load-fields')).toBeNull()
  })
})

describe('DcBackupArchFields', () => {
  it('stores a backup mode and an architecture as single patches', async () => {
    renderIt(<DcBackupArchFields />)
    await screen.findByTestId('dc-backup-arch-fields')
    await userEvent.click(screen.getByRole('button', { name: 'Hybrid' }))
    await waitFor(() => expect(campus.setDcLoad).toHaveBeenLastCalledWith('Site A', { backup: { mode: 'hybrid' } }))
    await userEvent.selectOptions(screen.getByLabelText('Power architecture'), 'dc_800v')
    await waitFor(() => expect(campus.setDcLoad).toHaveBeenLastCalledWith('Site A', { architecture: 'dc_800v' }))
  })

  it('shows only the architecture in the Expert architecture section', async () => {
    renderIt(<DcBackupArchFields only="architecture" />)
    await screen.findByLabelText('Power architecture')
    expect(screen.queryByTestId('dc-backup-hint')).toBeNull()
  })
})

describe('DC set-up fields: states UX asked for', () => {
  it('flags an out-of-range critical share, label first', async () => {
    renderIt(<DcLoadFields />)
    const share = await screen.findByLabelText('Critical load share (%)')
    await userEvent.clear(share)
    await userEvent.type(share, '120')
    expect(share.getAttribute('aria-invalid')).toBe('true')
    expect(screen.getByTestId('dc-load-invalid').textContent).toBe('Critical load share (%): enter a value above 0 and up to 100.')
  })

  it('says why Save is disabled when nothing changed', async () => {
    renderIt(<DcLoadFields />)
    await screen.findByTestId('dc-load-fields')
    expect(screen.getByTestId('dc-load-save-note').textContent).toContain('Nothing changed yet.')
  })

  it('is one read-only line with every control disabled for a read-only project', async () => {
    ui.readOnly = true
    renderIt(<><DcLoadFields /><DcBackupArchFields /></>)
    await screen.findByTestId('dc-load-fields')
    expect(screen.getAllByTestId('dc-read-only')).toHaveLength(2)
    expect(screen.getByTestId('dc-load-save-note').textContent).not.toContain('Undo restores')
    expect((screen.getByLabelText('PUE at design') as HTMLInputElement).disabled).toBe(true)
    expect((screen.getByLabelText('Critical load share (%)') as HTMLInputElement).disabled).toBe(true)
    expect((screen.getByLabelText('Power architecture') as HTMLSelectElement).disabled).toBe(true)
    await userEvent.click(screen.getByRole('button', { name: 'Hybrid' }))
    expect(campus.setDcLoad).not.toHaveBeenCalled()
  })
})

describe('DC set-up fields: the values sent and the refresh after a save', () => {
  it.each([['90', 0.9], ['75.5', 0.755]])('sends a critical share of %s %% as the fraction %s', async (typed, fraction) => {
    renderIt(<DcLoadFields />)
    const share = await screen.findByLabelText('Critical load share (%)')
    await userEvent.clear(share)
    await userEvent.type(share, typed)
    await userEvent.click(screen.getByRole('button', { name: 'Save' }))
    await waitFor(() => expect(campus.setDcLoad).toHaveBeenCalledWith('Site A', { critical_share: fraction }))
  })

  it('refreshes the stored set-up and the results after a save', async () => {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    const seen: unknown[] = []
    const real = client.invalidateQueries.bind(client)
    client.invalidateQueries = ((f: { queryKey: unknown }) => { seen.push(f.queryKey); return real(f as never) }) as never
    renderIt(<DcBackupArchFields />, client)
    await userEvent.selectOptions(await screen.findByLabelText('Power architecture'), 'dc_800v')
    await waitFor(() => expect(campus.setDcLoad).toHaveBeenCalled())
    await waitFor(() => expect(seen).toContainEqual(nk('Site A', 'adequacy', 'eh_template')))
    expect(seen).toContainEqual(nk('Site A', 'results'))
  })
})

describe('DC set-up fields: a PUE that is not a finite number', () => {
  it('refuses Infinity before sending', async () => {
    renderIt(<DcLoadFields />)
    const pue = await screen.findByLabelText('PUE at design')
    await userEvent.clear(pue)
    await userEvent.type(pue, 'Infinity')
    expect(screen.getByTestId('dc-load-invalid').textContent).toContain('PUE at design: enter 1 or more.')
    expect(screen.getByRole('button', { name: 'Save' }).hasAttribute('disabled')).toBe(true)
  })
})

describe('DC set-up fields: the IT load (te 20)', () => {
  const ONE = [{ cod: '2030-01-01', it_mw: 36 }]
  const STAGED = [{ cod: '2027-01-01', it_mw: 12 }, { cod: '2030-01-01', it_mw: 24 }, { cod: '2035-01-01', it_mw: 36 }]

  it('shows the stored IT load under the create form label and saves it as the one phase', async () => {
    results.getEhTemplate.mockResolvedValue({ dc_load: { spec: { ...SPEC, phases: ONE } } })
    renderIt(<DcLoadFields />)
    const it_ = await screen.findByLabelText('IT load')
    expect((it_ as HTMLInputElement).value).toBe('36')
    await userEvent.clear(it_)
    await userEvent.type(it_, '20')
    await userEvent.click(screen.getByRole('button', { name: 'Save' }))
    await waitFor(() => expect(campus.setDcLoad).toHaveBeenCalledWith('Site A', { phases: [{ it_mw: 20 }] }))
  })

  it('gives each staged phase its own field and sends every phase in order', async () => {
    results.getEhTemplate.mockResolvedValue({ dc_load: { spec: { ...SPEC, phases: STAGED } } })
    renderIt(<DcLoadFields />)
    const mid = await screen.findByLabelText('IT load from 2030')
    expect(screen.getByLabelText('IT load from 2027')).toBeTruthy()
    expect(screen.getByLabelText('IT load from 2035')).toBeTruthy()
    await userEvent.clear(mid)
    await userEvent.type(mid, '30')
    await userEvent.click(screen.getByRole('button', { name: 'Save' }))
    await waitFor(() => expect(campus.setDcLoad).toHaveBeenCalledWith('Site A',
      { phases: [{ it_mw: 12 }, { it_mw: 30 }, { it_mw: 36 }] }))
  })

  it.each(['0', '-2', 'abc'])('refuses an IT load of %s before sending, label first', async v => {
    results.getEhTemplate.mockResolvedValue({ dc_load: { spec: { ...SPEC, phases: ONE } } })
    renderIt(<DcLoadFields />)
    const it_ = await screen.findByLabelText('IT load')
    await userEvent.clear(it_)
    await userEvent.type(it_, v)
    expect(screen.getByRole('button', { name: 'Save' }).hasAttribute('disabled')).toBe(true)
    expect(screen.getByTestId('dc-load-invalid').textContent).toBe('IT load: enter a number above 0 (MW).')
    expect(campus.setDcLoad).not.toHaveBeenCalled()
  })

  it('opens a server refusal on a phase with the IT load label', async () => {
    results.getEhTemplate.mockResolvedValue({ dc_load: { spec: { ...SPEC, phases: ONE } } })
    campus.setDcLoad.mockRejectedValue(refusal({ error_kind: 'dc_load_invalid', field: 'dc_load.phases',
      message: 'dc_load.phases: the 2030 peak is 80.0 MW, above the connection.' }))
    renderIt(<DcLoadFields />)
    const it_ = await screen.findByLabelText('IT load')
    await userEvent.clear(it_)
    await userEvent.type(it_, '60')
    await userEvent.click(screen.getByRole('button', { name: 'Save' }))
    expect((await screen.findByTestId('dc-load-refusal')).textContent)
      .toBe('IT load: the 2030 peak is 80.0 MW, above the connection.')
    expect((it_ as HTMLInputElement).value).toBe('60')
  })

  it('disables the IT load on a read-only project', async () => {
    ui.readOnly = true
    results.getEhTemplate.mockResolvedValue({ dc_load: { spec: { ...SPEC, phases: ONE } } })
    renderIt(<DcLoadFields />)
    expect((await screen.findByLabelText('IT load')).hasAttribute('disabled')).toBe(true)
  })
})

// te 20 S2: a value still at the template's reads as assumed, a bare chip after
// it, with one key per panel; the server's `dc_load.assumed` decides (UX 36 U1–U5).
describe('DC set-up fields: the assumed marks (te 20 S2)', () => {
  const STAGED = [{ cod: '2027-01-01', it_mw: 12 }, { cod: '2030-01-01', it_mw: 24 }, { cod: '2035-01-01', it_mw: 36 }]
  const ALL = ['phases', 'pue_at_design', 'critical_share', 'backup.mode', 'architecture']
  const chips = () => screen.queryAllByTestId(/^dc-assumed-/).map(el => el.getAttribute('data-testid'))

  it('marks every phase row of a fresh staged project, every field, and keys each panel once', async () => {
    results.getEhTemplate.mockResolvedValue({ dc_load: { spec: { ...SPEC, phases: STAGED }, assumed: ALL } })
    renderIt(<><DcLoadFields /><DcBackupArchFields /></>)
    await screen.findByLabelText('IT load from 2030')
    expect(chips()).toEqual(['dc-assumed-phases', 'dc-assumed-phases', 'dc-assumed-phases',
      'dc-assumed-pue_at_design', 'dc-assumed-critical_share', 'dc-assumed-backup.mode', 'dc-assumed-architecture'])
    for (const el of screen.getAllByTestId(/^dc-assumed-/)) expect(el.textContent).toBe('Assumed')
    expect(screen.getAllByTestId('dc-load-assumed-key')).toHaveLength(1)
    expect(screen.getAllByTestId('dc-backup-arch-assumed-key')).toHaveLength(1)
    expect(screen.getByTestId('dc-load-assumed-key').textContent).toBe('Assumed a default value, used until you set your own.')
  })

  it('puts the chip after the value, so the input keeps its column', async () => {
    results.getEhTemplate.mockResolvedValue({ dc_load: { spec: { ...SPEC, phases: STAGED }, assumed: ALL } })
    renderIt(<DcLoadFields />)
    const row = (await screen.findByLabelText('IT load from 2027')).closest('label') as HTMLElement
    const kids = [...row.children].map(el => el.tagName === 'INPUT' ? 'input' : el.getAttribute('data-testid') ?? el.textContent)
    expect(kids).toEqual(['IT load from 2027', 'input', 'MW', 'dc-assumed-phases'])
    const pue = screen.getByLabelText('PUE at design').closest('label') as HTMLElement
    expect(pue.lastElementChild?.getAttribute('data-testid')).toBe('dc-assumed-pue_at_design')
  })

  it('shows no chip or key for a field the user changed', async () => {
    results.getEhTemplate.mockResolvedValue({ dc_load: { spec: { ...SPEC, phases: STAGED }, assumed: ['backup.mode'] } })
    renderIt(<><DcLoadFields /><DcBackupArchFields /></>)
    await screen.findByLabelText('IT load from 2030')
    expect(chips()).toEqual(['dc-assumed-backup.mode'])
    expect(screen.queryByTestId('dc-load-assumed-key')).toBeNull()
    expect(screen.getByTestId('dc-backup-arch-assumed-key')).toBeTruthy()
  })

  it('keeps the chips and the key on a read-only project', async () => {
    ui.readOnly = true
    results.getEhTemplate.mockResolvedValue({ dc_load: { spec: { ...SPEC, phases: STAGED }, assumed: ALL } })
    renderIt(<DcLoadFields />)
    await screen.findByLabelText('IT load from 2030')
    expect(chips()).toHaveLength(5)
    expect(screen.getByTestId('dc-load-assumed-key')).toBeTruthy()
  })

  it('marks only the architecture in the Expert Grid study, with one key for it and the comparison below', async () => {
    results.getEhTemplate.mockResolvedValue({ dc_load: { spec: SPEC, assumed: ALL } })
    renderIt(<><DcBackupArchFields only="architecture" /><DcArchitectureSection name="Site A" /></>)
    await screen.findByTestId('dc-architecture-own-assumed')
    expect(chips()).toEqual(['dc-assumed-architecture'])
    expect(screen.queryByTestId('dc-backup-arch-assumed-key')).toBeNull()
    expect(screen.getAllByTestId(/assumed-key$/).map(el => el.getAttribute('data-testid'))).toEqual(['dc-architecture-assumed-key'])
  })

  it('keeps the backup and architecture chips and their key on a read-only project', async () => {
    ui.readOnly = true
    results.getEhTemplate.mockResolvedValue({ dc_load: { spec: SPEC, assumed: ALL } })
    renderIt(<DcBackupArchFields />)
    await screen.findByLabelText('Power architecture')
    expect(chips()).toEqual(['dc-assumed-backup.mode', 'dc-assumed-architecture'])
    expect(screen.getByTestId('dc-backup-arch-assumed-key')).toBeTruthy()
  })

  it('sends no backup patch when the shown mode is clicked again', async () => {
    results.getEhTemplate.mockResolvedValue({ dc_load: { spec: SPEC, assumed: ALL } })
    renderIt(<DcBackupArchFields />)
    await userEvent.click(await screen.findByRole('button', { name: /^Gensets/ }))
    expect(campus.setDcLoad).not.toHaveBeenCalled()
  })
})
