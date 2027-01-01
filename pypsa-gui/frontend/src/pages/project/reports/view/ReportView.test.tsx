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
  expect(await screen.findByRole('heading', { level: 1, name: report.title }, { timeout: 10000 })).toBeTruthy()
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
  expect(within(table).getAllByRole('row')).toHaveLength(3)
  expect(within(table).getAllByText('2.0500 MW')[0].classList.contains('text-right')).toBe(true)
})

it('limits a large table to 500 data rows without rounding or omitting its count', async () => {
  vi.mocked(api.getReport).mockResolvedValue({
    ...report,
    sections: [{ ...report.sections[0], blocks: [{ type: 'table_ref', table_id: 'dispatch', caption: 'Dispatch measurements' }] }],
    tables: {
      dispatch: { ...report.tables.dispatch, rows: Array.from({ length: 501 }, (_, i) => [`Device ${i + 1}`, '2.0500 MW']) },
    },
  })
  mount()
  const table = await screen.findByRole('table', { name: 'Dispatch measurements' }, { timeout: 10000 })
  expect(within(table).getAllByRole('row')).toHaveLength(501)
  expect(within(table).getByText('Device 500')).toBeTruthy()
  expect(within(table).queryByText('Device 501')).toBeNull()
  expect(within(table).getAllByText('2.0500 MW')).toHaveLength(500)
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
  expect((screen.getByRole('combobox', { name: 'Report version' }) as HTMLSelectElement).value).toBe('3')
})

it('shows unknown evidence outside the open project and one viewer download per activation', async () => {
  vi.mocked(api.exportReport).mockResolvedValue({
    schema_version: 1, file_id: 'e41b95f0ba120277', filename: 'example.docx',
    mime: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
    size: 8, sha256: 'a'.repeat(64), kind: 'agent_export', uploaded_at: 0, blob_ready: true, version: 1,
  })
  const download = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {})
  useUIStore.setState({ currentProject: 'A different open project' })
  vi.mocked(api.getReport).mockResolvedValue({ ...report, version: 2 })
  const { user } = mount({ version: 2 })
  expect(await screen.findByText('Inputs not known for this report.')).toBeTruthy()
  expect(api.getEvidenceHash).not.toHaveBeenCalled()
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

it('shows an empty single-version report and only available download formats', async () => {
  vi.mocked(api.getReport).mockResolvedValue({ ...report, version: 1, sections: [] })
  vi.mocked(api.listReports).mockResolvedValue([{ ...meta, latest_version: 1 }])
  vi.mocked(api.getReportCapabilities).mockResolvedValue({ pdf: false })
  mount()
  expect(await screen.findByText('This report has no sections.')).toBeTruthy()
  expect(screen.queryByRole('button', { name: 'Compare versions' })).toBeNull()
  expect(screen.queryByRole('button', { name: 'Download PDF' })).toBeNull()
  expect(screen.getByRole('button', { name: 'Download Word' })).toBeTruthy()
})

it('does not add a blanket verification claim to a section with only matched tokens', async () => {
  vi.mocked(api.getReport).mockResolvedValue({
    ...report, sections: [{
      ...report.sections[0], blocks: [{ type: 'paragraph', md: 'Output was 13.75 MW.' }],
      audit: { verified: [{ text: '13.75 MW', path: '/example/output' }], unverified: [] },
    }],
  })
  mount()
  expect(await screen.findByText('Output was 13.75 MW.')).toBeTruthy()
  expect(screen.queryByText('Numbers not checked.')).toBeNull()
  expect(screen.queryByText(/backed by the calculation/)).toBeNull()
})

it('renders separate bullet items and links matching plain structured values without interpreting them', async () => {
  vi.mocked(api.getReport).mockResolvedValue({
    ...report,
    sections: [{
      ...report.sections[0],
      audit: { verified: [], unverified: ['8 units', '17 MW', '19 MW', '70 MW'] },
      blocks: [
        { type: 'bullets', items: ['First item\ncontinues on the next line', 'Second item has 8 units.'] },
        { type: 'field', key: 'Measured load', value: '17 MW and **plain words** with 8 units' },
        { type: 'callout', kind: 'disclosure', text: '19 MW and 170 MW' },
      ],
    }],
  })
  const { user } = mount()
  const list = within(await screen.findByRole('region', { name: 'Overview' }, { timeout: 10000 })).getByRole('list')
  expect(within(list).getAllByRole('listitem')).toHaveLength(2)
  expect(within(list).getByText(/First item\s+continues on the next line/)).toBeTruthy()
  expect(screen.getByText('and **plain words**', { exact: false })).toBeTruthy()
  for (const value of ['8 units', '17 MW', '19 MW']) {
    screen.getByRole('link', { name: value }).focus()
    await user.keyboard('{Enter}')
    expect(document.activeElement?.tagName).toBe('MARK')
    expect(document.activeElement?.textContent).toBe(value)
  }
  expect(document.querySelectorAll('mark.report-unverified')).toHaveLength(3)
})

it('keeps a withheld audit number linked to its section without marking unrelated structured text', async () => {
  vi.mocked(api.getReport).mockResolvedValue({
    ...report,
    sections: [{
      ...report.sections[0],
      audit: { verified: [], unverified: ['19 MW'] },
      note: "1 statement(s) withheld: each quoted a number that is not among this section's admitted facts.",
      blocks: [
        { type: 'callout', kind: 'gap', text: 'Withheld: 1 number could not be checked against the study; see Numbers to check.' },
        { type: 'field', key: 'Measured load', value: '19 MW' },
      ],
    }],
  })
  mount()
  const section = await screen.findByRole('region', { name: 'Overview' }, { timeout: 10000 })
  expect(screen.getByRole('link', { name: '19 MW' }).getAttribute('href')).toBe(`#${section.id}`)
  expect(section.querySelector('mark')).toBeNull()
})

it('puts a historical notice under each picture and beside the download controls', async () => {
  const earlier: api.ReportDocument = {
    ...report,
    version: 2,
    sections: [{
      ...report.sections[0],
      blocks: [
        { type: 'figure_ref', figure_id: 'layout', caption: 'First historical picture' },
        { type: 'figure_ref', figure_id: 'layout', caption: 'Second historical picture' },
      ],
    }],
  }
  vi.mocked(api.getReport).mockImplementation(async (_project, _id, version) =>
    version === 2 ? earlier : { ...earlier, version: 3 },
  )
  const { update } = mount({ version: 2 })
  const first = await screen.findByRole('img', { name: 'First historical picture' })
  fireEvent.error(first)
  const historicalNotice = 'This picture may be from a newer version of the report. The text and tables are from version 2.'
  const downloadNotice = 'Pictures in this file may be from a newer version.'
  for (const figure of screen.getAllByRole('figure')) {
    expect(within(figure).getByText(historicalNotice)).toBeTruthy()
  }
  expect(screen.getAllByRole('figure')).toHaveLength(2)
  expect(screen.getByText('First historical picture')).toBeTruthy()
  expect(screen.getByText('The figure could not be loaded.')).toBeTruthy()
  const downloads = within(screen.getByRole('group', { name: 'Download report' }))
  expect(downloads.getByText(downloadNotice)).toBeTruthy()
  expect(downloads.getByRole('button', { name: 'Download Word' })).toBeTruthy()
  expect(await downloads.findByRole('button', { name: 'Download PDF' }, { timeout: 10000 })).toBeTruthy()

  update({ version: 3 })
  await screen.findByRole('img', { name: 'First historical picture' })
  expect(screen.queryByText(historicalNotice)).toBeNull()
  expect(screen.queryByText(downloadNotice)).toBeNull()
})

it('lists only the latest 200 versions while reading and downloading a pinned older version', async () => {
  vi.mocked(api.listReports).mockResolvedValue([{ ...meta, latest_version: 205 }])
  vi.mocked(api.getReport).mockResolvedValue({ ...report, version: 2 })
  vi.mocked(api.exportReport).mockRejectedValue(new Error('Example export refusal'))
  const { user } = mount({ version: 2 })
  await screen.findByText('Older versions are kept. Only the latest 200 are listed.')
  const select = screen.getByRole('combobox', { name: 'Report version' })
  const options = within(select).getAllByRole('option', { name: /^Version / })
  expect(options).toHaveLength(200)
  expect(options[0].textContent).toBe('Version 205')
  expect(options[199].textContent).toBe('Version 6')
  expect(screen.getByText('Version 2', { selector: 'span' })).toBeTruthy()
  await user.click(screen.getByRole('button', { name: 'Download Word' }))
  expect(api.exportReport).toHaveBeenCalledWith(projectId, reportId, { version: 2, format: 'docx' })
})

it('uses sparse published versions and the explicit older-version flag in the report actions', async () => {
  vi.mocked(api.listReports).mockResolvedValue([{ ...meta, latest_version: 4, available_versions: [4, 1], has_older_versions: false }])
  vi.mocked(api.getReport).mockResolvedValue({ ...report, version: 4 })
  vi.mocked(api.getVersionDiff).mockResolvedValue({ a: 1, b: 4, sections: [] })
  const { user } = mount()
  const select = await screen.findByRole('combobox', { name: 'Report version' })
  expect(Array.from((select as HTMLSelectElement).options).map(option => option.value)).toEqual(['4', '1'])
  expect(screen.queryByText(/older versions are kept/i)).toBeNull()
  await user.click(screen.getByRole('button', { name: 'Compare versions' }))
  expect(api.getVersionDiff).toHaveBeenCalledWith(projectId, reportId, 1, 4)
})

it('keeps surrounding Markdown and audit marks when capping a 501-row Markdown table', async () => {
  const rows = Array.from({ length: 501 }, (_, i) => `| Meter ${i + 1} | 2.0500 MW |`)
  vi.mocked(api.getReport).mockResolvedValue({
    ...report,
    sections: [{
      ...report.sections[0],
      blocks: [{
        type: 'paragraph',
        md: ['Before the table: 13.75 MW.', '', '| Device | Reading |', '| --- | ---: |',
          ...rows, '', 'After the table. [Source notes](https://example.invalid/notes)'].join('\n'),
      }],
    }],
  })
  mount()
  const table = await screen.findByRole('table', {}, { timeout: 10000 })
  expect(within(table).getAllByRole('row')).toHaveLength(501)
  expect(within(table).getByText('Meter 500')).toBeTruthy()
  expect(within(table).queryByText('Meter 501')).toBeNull()
  expect(screen.getByText('1 more row.')).toBeTruthy()
  expect(screen.getByText(/Before the table/)).toBeTruthy()
  expect(screen.getByText(/After the table/)).toBeTruthy()
  expect(document.querySelector('mark.report-unverified')?.textContent).toBe('13.75 MW')
  expect(screen.queryByRole('link', { name: /Source notes/ })).toBeNull()
})
