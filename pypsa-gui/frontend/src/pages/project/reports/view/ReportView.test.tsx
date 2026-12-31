// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import * as api from '../../../../api/reports'
import { useUIStore } from '../../../../store/uiStore'
import { ReportView, type ReportViewProps } from './ReportView'
import { meta, projectId, report, reportId } from './reportFixtures'

vi.mock('../../../../api/reports', { spy: true })

function mount(overrides: Partial<ReportViewProps> = {}) {
  const cache = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const props = { projectId, reportId, onBack: vi.fn(), onVersion: vi.fn(), ...overrides }
  const wrap = (p: ReportViewProps) => <QueryClientProvider client={cache}><ReportView {...p} /></QueryClientProvider>
  const view = render(wrap(props))
  return { ...view, ...props, user: userEvent.setup(), update: (p: Partial<ReportViewProps>) => view.rerender(wrap({ ...props, ...p })) }
}

beforeEach(() => {
  useUIStore.setState({ currentProject: projectId, projectMismatch: null, readOnlyReason: 'viewer' })
  vi.mocked(api.getReport).mockResolvedValue(report)
  vi.mocked(api.listReports).mockResolvedValue([meta])
  vi.mocked(api.getEvidenceHash).mockResolvedValue({ evidence_hash: report.evidence_hash, sections_ok: 1, sections_total: 3 })
  vi.mocked(api.getReportCapabilities).mockResolvedValue({ pdf: true })
})
afterEach(() => {
  cleanup()
  vi.resetAllMocks()
})

it('reads every report block with native numbers, safe markdown, one h1 and navigable audit marks', async () => {
  const { user } = mount()
  expect(await screen.findByRole('heading', { level: 1, name: report.title })).toBeTruthy()
  expect(screen.getAllByRole('heading', { level: 1 })).toHaveLength(1)
  expect(screen.getByText('Written by the assistant')).toBeTruthy()
  expect(screen.getByText('From the calculation')).toBeTruthy()
  expect(screen.getByText('Edited by you')).toBeTruthy()
  expect(screen.getByText('Not established')).toBeTruthy()
  expect(screen.getByText('Skipped')).toBeTruthy()
  expect(screen.getByText('The inspection result was unavailable.')).toBeTruthy()
  expect(screen.getByText('The follow-up was skipped for this version.')).toBeTruthy()
  expect(screen.getByText('Measurements cover the first work shift.')).toBeTruthy()
  expect(screen.getByText('06:00 to 14:00')).toBeTruthy()
  expect(screen.getByText('Inputs match this report.')).toBeTruthy()
  expect(screen.getByText(/2 numbers aren.t backed by the calculation/)).toBeTruthy()
  const auditLink = screen.getByRole('link', { name: '13.75 MW' })
  auditLink.focus()
  await user.keyboard('{Enter}')
  expect(document.activeElement?.tagName.toLowerCase()).toBe('mark')
  expect(document.activeElement?.getAttribute('aria-label')).toMatch(/not backed by the calculation/i)
  const contents = screen.getByRole('navigation', { name: 'Contents' })
  expect(within(contents).getByRole('link', { name: 'Overview' })).toBeTruthy()
  expect(screen.getByText(/Example image description/)).toBeTruthy()
  expect(screen.getByText(/report notes.*example.invalid/)).toBeTruthy()
  expect(screen.queryByRole('link', { name: /report notes/ })).toBeNull()
  expect(screen.getByText(/<b>printed words<\/b>/)).toBeTruthy()
  const image = screen.getByRole('img', { name: 'Existing layout' })
  expect(image.getAttribute('src')).toBe(api.reportFigureUrl(projectId, reportId, 'layout'))
  expect(screen.getAllByRole('img')).toHaveLength(1)
  fireEvent.error(image)
  expect(screen.getByText('Existing layout')).toBeTruthy()
  expect(screen.getByText('The figure could not be loaded.')).toBeTruthy()
  expect(screen.queryByRole('img')).toBeNull()
  const table = screen.getByRole('table', { name: 'Dispatch measurements' })
  expect(within(table).getAllByRole('row')).toHaveLength(501)
  expect(within(table).getAllByText('2.0500 MW')[0].classList.contains('text-right')).toBe(true)
  expect(screen.getByText('1 more row.')).toBeTruthy()
})

it('isolates unknown blocks and own-key misses and does not imply that missing audit data was checked', async () => {
  const section = report.sections[0]
  vi.mocked(api.getReport).mockResolvedValueOnce({
    ...report, sections: [{
      ...section, audit: undefined as unknown as typeof section.audit,
      blocks: [
        { type: 'table_ref', table_id: 'constructor' },
        { type: 'figure_ref', figure_id: 'missing', caption: 'Caption remains' },
        { type: 'unknown' } as unknown as api.Block,
        { type: 'field', key: 'Good field', value: 'Keeps reading' },
      ],
    }],
  })
  mount()
  expect(await screen.findByText('Numbers not checked.')).toBeTruthy()
  expect(screen.getByText('This table is missing.')).toBeTruthy()
  expect(screen.getByText('This figure is missing.')).toBeTruthy()
  expect(screen.getByText('Caption remains')).toBeTruthy()
  expect(screen.getByText('This part can’t be shown here.')).toBeTruthy()
  expect(screen.getByText('Keeps reading')).toBeTruthy()
})

it('never places a late explicit version under a newer selection', async () => {
  let resolveOld!: (value: api.ReportDocument) => void
  vi.mocked(api.getReport).mockImplementation((_project, _report, version) =>
    version === 2 ? new Promise(resolve => { resolveOld = resolve }) : Promise.resolve(report),
  )
  const { update } = mount({ version: 2 })
  await screen.findByText('Loading the report…')
  update({ version: 3 })
  expect(await screen.findByRole('heading', { level: 1, name: report.title })).toBeTruthy()
  await act(async () => { resolveOld({ ...report, version: 2, title: 'Earlier specimen title' }) })
  expect(screen.queryByText('Earlier specimen title')).toBeNull()
  expect(screen.getByText('Version 3')).toBeTruthy()
})

it('shows unknown evidence outside the open project and one viewer download per activation', async () => {
  vi.mocked(api.exportReport).mockResolvedValue({ file_id: 'example-file', filename: 'example.docx' } as Awaited<ReturnType<typeof api.exportReport>>)
  const download = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {})
  useUIStore.setState({ currentProject: 'A different open project' })
  vi.mocked(api.getReport).mockResolvedValue({ ...report, version: 2 })
  const { user } = mount({ version: 2 })
  expect(await screen.findByText('Inputs not known for this report.')).toBeTruthy()
  expect(api.getEvidenceHash).not.toHaveBeenCalled()
  expect(screen.getByText(/Figures can reflect a newer version/)).toBeTruthy()
  const button = screen.getByRole('button', { name: 'Download Word' })
  await user.click(button)
  expect(api.exportReport).toHaveBeenCalledWith(projectId, reportId, { version: 2, format: 'docx' })
  expect(download).toHaveBeenCalledTimes(1)
  expect(screen.getByRole('button', { name: 'Download PDF' })).toBeTruthy()
  expect(screen.queryByRole('button', { name: /edit report/i })).toBeNull()
  download.mockRestore()
})

it('keeps the back action and the server sentence available when the report was removed', async () => {
  vi.mocked(api.getReport).mockRejectedValueOnce(new Error('The example report has been removed.'))
  const { onBack, user } = mount()
  expect(await screen.findByText('The example report has been removed.')).toBeTruthy()
  await user.click(screen.getByRole('button', { name: 'Back to reports' }))
  expect(onBack).toHaveBeenCalledOnce()
})
