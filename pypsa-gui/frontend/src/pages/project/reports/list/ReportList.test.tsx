// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import * as api from '../../../../api/reports'
import { useProjectFlow } from '../../../../hooks/useProjectFlow'
import { useUIStore } from '../../../../store/uiStore'
import { ReportList, type ReportStates } from './ReportList'

const download = vi.hoisted(() => vi.fn())
vi.mock('../../../reports/ReportViewer', () => ({
  REPORT_CAPABILITIES_KEY: (project: string) => ['reports', 'capabilities', project],
  REPORT_DOC_KEY: (project: string, id: string) => ['reports', 'doc', project, id, null],
  downloadExport: download,
}))
vi.mock('../../../../api/reports', { spy: true })
vi.mock('../../../../hooks/useProjectFlow', () => ({ useProjectFlow: vi.fn() }))
vi.mock('../../../../api/chat', () => ({ getChatHealth: async () => ({ chat_ready: true }) }))

const project = 'Example project'
const current: api.ReportMeta = {
  report_id: 'current', title: '<b>Example current</b>', evidence_hash: 'current-hash',
  created_at: '2026-12-31T12:00:00Z', updated_at: '2026-12-31T12:30:00Z',
  mode: 'generated', model: 'Example model', latest_version: 2,
}
const changed: api.ReportMeta = {
  ...current, report_id: 'changed', title: 'Example changed', evidence_hash: 'earlier-hash',
  created_at: '2026-12-30T12:00:00Z', latest_version: 1, mode: 'evidence_only', model: null,
}
const unknown: api.ReportMeta = {
  ...changed, report_id: 'unknown', title: 'Example unknown', evidence_hash: '',
}

function mount(projectId = project, states?: ReportStates) {
  const onOpen = vi.fn()
  const onEdited = vi.fn()
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const view = render(<QueryClientProvider client={client}><ReportList {...{ projectId, onOpen, onEdited, states }} /></QueryClientProvider>)
  return { ...view, onOpen, onEdited, client }
}

function row(title: string) {
  return within(screen.getByRole('listitem', { name: title }))
}
function click(name: string, from: typeof screen | ReturnType<typeof within> = screen) {
  fireEvent.click(from.getByRole('button', { name }))
}

beforeEach(() => {
  vi.resetAllMocks()
  useUIStore.setState({ currentProject: project, projectMismatch: null, readOnlyReason: 'writable' })
  setProjectFreshness('fresh')
  vi.mocked(api.listReports).mockResolvedValue([changed, unknown, current])
  vi.mocked(api.getEvidenceHash).mockResolvedValue({ evidence_hash: 'current-hash', sections_ok: 2, sections_total: 3 })
  vi.mocked(api.getReportCapabilities).mockResolvedValue({ pdf: true })
  vi.mocked(api.getGenerateStatus).mockResolvedValue(null)
})

function setProjectFreshness(freshness: 'fresh' | 'not_run' | 'stale' | 'uncompared') {
  vi.mocked(useProjectFlow).mockReturnValue({
    flow: null, isError: false, isPending: false, refetch: vi.fn(),
    section: () => ({ section: 'results', label: 'Results', state: null, required: true, items: [], summary: null, freshness }),
  })
}

describe('project reports', () => {
  it('gives the shared loading component the thing being loaded', async () => {
    vi.mocked(api.listReports).mockReturnValue(new Promise(() => {}))
    mount(project, {
      Empty: () => null,
      Failed: () => null,
      Loading: ({ what }) => <p role="status">Loading {what}</p>,
    })
    expect(await screen.findByText('Loading reports')).toBeTruthy()
  })

  it('requires a calculation even when model-only evidence has established sections', async () => {
    setProjectFreshness('not_run')
    mount()
    await screen.findByText('Run a study before making a report.')
    click('Make a report')
    expect(screen.queryByRole('dialog')).toBeNull()
    expect(api.createEvidenceOnlyReport).not.toHaveBeenCalled()
  })

  it('shows newest first, with visible, distinct freshness and literal title text', async () => {
    const { onOpen } = mount()
    await screen.findByText('Inputs or results changed since')
    const list = screen.getByRole('list', { name: 'Reports' })
    expect(within(list).getAllByRole('listitem').map(el => el.getAttribute('aria-label'))).toEqual([
      current.title, changed.title, unknown.title,
    ])
    expect(row(unknown.title).getByText('Could not be compared')).toBeTruthy()
    expect(row(current.title).queryByText(/could not be compared|changed since/i)).toBeNull()
    expect(row(current.title).getByText(/Example model/)).toBeTruthy()
    expect(row(current.title).getByText('2 versions')).toBeTruthy()
    expect(list.querySelector('b')).toBeNull()
    expect(list.querySelector('time')?.dateTime).toBe(current.created_at)
    click(current.title, row(current.title))
    expect(onOpen).toHaveBeenCalledWith('current')
  })

  it('does not compare to another open project’s evidence', async () => {
    mount('Example closed')
    await screen.findByText(current.title)
    expect(screen.getAllByText('Could not be compared')).toHaveLength(3)
    expect(api.getEvidenceHash).not.toHaveBeenCalled()
    expect(api.getGenerateStatus).not.toHaveBeenCalled()
    expect(screen.getByText('Open this project to make a report.')).toBeTruthy()
  })

  it('does not treat a failed evidence refresh as a match', async () => {
    vi.mocked(api.getEvidenceHash).mockRejectedValue(Error('Example unavailable'))
    mount()
    await screen.findByText(current.title)
    expect(screen.getAllByText('Could not be compared')).toHaveLength(3)
  })

  it('offers a retry if the list cannot be read, then shows its empty state', async () => {
    vi.mocked(api.listReports).mockRejectedValueOnce(Error('Example list refusal')).mockResolvedValue([])
    mount()
    await screen.findByText('Example list refusal')
    click('Try again')
    await screen.findByText('No reports yet.')
  })

  it('refreshes the mounted list and opens a newly made tables report without a reload', async () => {
    const newReport = { ...current, report_id: 'new', title: 'Example new report', mode: 'evidence_only' as const }
    vi.mocked(api.createEvidenceOnlyReport).mockImplementation(async () => {
      vi.mocked(api.listReports).mockResolvedValue([newReport, current])
      return newReport as Awaited<ReturnType<typeof api.createEvidenceOnlyReport>>
    })
    const { onOpen } = mount()
    await waitFor(() => expect(screen.getByRole('button', { name: 'Make a report' }).hasAttribute('aria-disabled')).toBe(false))
    click('Make a report')
    click('Make the report')
    await screen.findByText('Example new report')
    click('Open')
    expect(onOpen).toHaveBeenCalledWith('new')
  })

  it('shows no writing controls for a viewer while preserving downloads', async () => {
    useUIStore.setState({ readOnlyReason: 'viewer' })
    mount()
    await screen.findByText(current.title)
    expect(screen.queryByRole('button', { name: 'Make a report' })).toBeNull()
    expect(screen.queryByRole('button', { name: 'More' })).toBeNull()
    expect(screen.queryByRole('button', { name: 'Delete' })).toBeNull()
    expect(row(current.title).getByRole('button', { name: 'Download Word' })).toBeTruthy()
    expect(row(current.title).getByRole('button', { name: 'Download PDF' })).toBeTruthy()
    expect(screen.getByText(/You can view this project/)).toBeTruthy()
  })

  it('exports the listed version as Word and PDF through the existing server route', async () => {
    const upload = { file_id: 'example', filename: 'Example.docx' } as Awaited<ReturnType<typeof api.exportReport>>
    vi.mocked(api.exportReport).mockResolvedValue(upload)
    mount()
    await screen.findByText(current.title)
    click('Download Word', row(current.title))
    await waitFor(() => expect(download).toHaveBeenCalledWith(project, upload))
    click('Download PDF', row(current.title))
    await waitFor(() => expect(download).toHaveBeenCalledTimes(2))
    expect(api.exportReport).toHaveBeenNthCalledWith(1, project, 'current', { version: 2, format: 'docx' })
    expect(api.exportReport).toHaveBeenNthCalledWith(2, project, 'current', { version: 2, format: 'pdf' })
  })

  it('shows a server download refusal and omits PDF when unavailable', async () => {
    vi.mocked(api.getReportCapabilities).mockResolvedValue({ pdf: false })
    vi.mocked(api.exportReport).mockRejectedValue(Error('Example export refusal'))
    mount()
    await screen.findByText(current.title)
    click('Download Word', row(current.title))
    await screen.findByText('Example export refusal')
    expect(download).not.toHaveBeenCalled()
    expect(screen.queryByRole('button', { name: 'Download PDF' })).toBeNull()
  })

  it('focuses Keep, names the versions, and sends only one delete on confirmation', async () => {
    let finish!: (v: api.DeleteReportResponse) => void
    vi.mocked(api.deleteReport).mockReturnValue(new Promise(resolve => { finish = resolve }))
    const { onEdited } = mount()
    await screen.findByText(current.title)
    click('More', row(current.title))
    click('Delete', row(current.title))
    const dialog = within(screen.getByRole('dialog'))
    expect(document.activeElement).toBe(dialog.getByRole('button', { name: 'Keep' }))
    expect(dialog.getByText(/Delete <b>Example current<\/b> and all 2 versions/)).toBeTruthy()
    expect(api.deleteReport).not.toHaveBeenCalled()
    act(() => { click('Delete report', dialog); click('Delete report', dialog) })
    await waitFor(() => expect(api.deleteReport).toHaveBeenCalledTimes(1))
    vi.mocked(api.listReports).mockResolvedValue([changed, unknown])
    finish({ report_id: 'current', deleted: true })
    await waitFor(() => expect(screen.queryByText(current.title)).toBeNull())
    expect(onEdited).toHaveBeenCalledTimes(1)
  })

  it('keeps a refused deletion’s row and exposes the reason', async () => {
    vi.mocked(api.deleteReport).mockRejectedValue(Error('Example delete refusal'))
    mount()
    await screen.findByText(current.title)
    click('More', row(current.title))
    click('Delete', row(current.title))
    click('Delete report', within(screen.getByRole('dialog')))
    await screen.findByText('Example delete refusal')
    click('Keep', within(screen.getByRole('dialog')))
    expect(row(current.title).getByText(current.title)).toBeTruthy()
  })
})
