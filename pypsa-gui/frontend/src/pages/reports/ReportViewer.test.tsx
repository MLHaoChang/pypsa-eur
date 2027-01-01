/**
 * The report viewer (WP7a) renders a `ReportDocument` exactly as the backend
 * stored it: sections in order, prose through ChatMarkdown, tables and
 * figures from the document's own `tables` / `figures` maps, callouts as
 * labelled boxes, a not-established section stating its note, and every
 * number the audit could not find in the evidence wrapped in a `<mark>`.
 * Export posts to the export route and hands the blob URL to an anchor.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, render, screen, waitFor, within } from '@testing-library/react'
import { renderToStaticMarkup } from 'react-dom/server'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import type {
  ReportDocument, ReportJobRecord, ReportMeta, ReportTemplateState, RoundTripResponse, TemplateOutline,
} from '../../api/reports'
import type { UploadMeta } from '../../api/uploads'
import { ReportViewer } from './ReportViewer'

const api = vi.hoisted(() => ({
  getReport: vi.fn(),
  exportReport: vi.fn(),
  getGenerateStatus: vi.fn(),
  regenerateSection: vi.fn(),
  abortGenerate: vi.fn(),
  // WP11
  getReportTemplate: vi.fn(),
  setReportTemplate: vi.fn(),
  putMappingPlan: vi.fn(),
  proposeMappingPlan: vi.fn(),
  // WP14
  getReportCapabilities: vi.fn(),
  getVersionDiff: vi.fn(),
  uploadRoundTrip: vi.fn(),
  // 07g
  listReportComments: vi.fn(),
  addReportComment: vi.fn(),
}))

vi.mock('../../api/reports', async () => {
  const real = await vi.importActual<typeof import('../../api/reports')>('../../api/reports')
  return { ...real, ...api }
})

const uploads = vi.hoisted(() => ({ listUploads: vi.fn(), uploadFile: vi.fn() }))
vi.mock('../../api/uploads', async () => {
  const real = await vi.importActual<typeof import('../../api/uploads')>('../../api/uploads')
  return { ...real, ...uploads }
})

const docx = vi.hoisted(() => ({ renderAsync: vi.fn() }))
vi.mock('docx-preview', () => ({ renderAsync: docx.renderAsync }))

const toast = vi.hoisted(() => ({ success: vi.fn(), error: vi.fn() }))
vi.mock('react-hot-toast', () => ({ default: toast }))

const REPORT_ID = 'a1b2c3d4e5f60718'

const META: ReportMeta = {
  report_id: REPORT_ID,
  title: 'Study report — Demo',
  created_at: '2026-09-28T10:00:00+00:00',
  updated_at: '2026-09-28T10:00:00+00:00',
  latest_version: 1,
  mode: 'evidence_only',
  evidence_hash: 'deadbeef',
  profile_id: null,
  model: null,
}

export const FIXTURE: ReportDocument = {
  schema_version: 1,
  report_id: REPORT_ID,
  version: 1,
  title: 'Study report — Demo',
  language: 'en',
  created_at: '2026-09-28T10:00:00+00:00',
  evidence_hash: 'deadbeef',
  profile_id: null,
  model: null,
  mode: 'evidence_only',
  template_file_id: null,
  sections: [
    {
      section_id: 'summary',
      heading: 'Executive summary',
      source: 'llm',
      status: 'ok',
      blocks: [
        { type: 'paragraph', md: 'LOLE is **2.4** h/yr and the cost at target is 1,250 EUR.' },
        { type: 'bullets', items: ['First point with 3.1 %', 'Second point'] },
      ],
      note: null,
      audit: { unverified: ['2.4'], verified: [{ text: '1,250', path: '/cost' }] },
    },
    {
      section_id: 'frontier',
      heading: 'Cost–reliability frontier',
      source: 'code',
      status: 'ok',
      blocks: [
        { type: 'table_ref', table_id: 'frontier', caption: 'Frontier points' },
        { type: 'figure_ref', figure_id: 'frontier', caption: 'Frontier plot' },
        { type: 'table_ref', table_id: 't_missing', caption: null },
      ],
      note: null,
      audit: { unverified: [], verified: [] },
    },
    {
      section_id: 'gates',
      heading: 'Certification gates',
      source: 'code',
      status: 'not_established',
      blocks: [
        { type: 'callout', kind: 'not_established', text: 'Gates: not established.' },
        { type: 'callout', kind: 'disclosure', text: 'Costs exclude shed cost.' },
        { type: 'callout', kind: 'gap', text: 'No MC certification in this session.' },
        { type: 'field', key: 'Archetype', value: 'strong_grid' },
      ],
      note: 'No MC certification ran in this session.',
      audit: { unverified: [], verified: [] },
    },
  ],
  tables: {
    frontier: {
      table_id: 'frontier',
      columns: ['Point', 'Cost (EUR)', 'ENS (‱)'],
      rows: [['A', '1,000', '12.0'], ['B', '1,250', '8.5']],
      caption: 'Frontier points',
      source_path: '/frontier/points',
    },
  },
  figures: {
    frontier: { figure_id: 'frontier', png_file: 'frontier.png', caption: 'Frontier plot', source_path: null },
  },
}

const COMMENTS_EMPTY = { report_id: REPORT_ID, latest_version: FIXTURE.version, digest: 'd1', comments: [] }

function renderViewer(meta: ReportMeta = META, extra: { currentEvidenceHash?: string | null } = {}) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const onBack = vi.fn()
  const view = render(
    <QueryClientProvider client={client}>
      <ReportViewer project="Demo" meta={meta} onBack={onBack} {...extra} />
    </QueryClientProvider>,
  )
  const rerender = (m: ReportMeta) => view.rerender(
    <QueryClientProvider client={client}>
      <ReportViewer project="Demo" meta={m} onBack={onBack} {...extra} />
    </QueryClientProvider>,
  )
  return { onBack, rerender }
}

function job(over: Partial<ReportJobRecord> = {}): ReportJobRecord {
  return {
    status: 'running',
    report_id: REPORT_ID,
    version: null,
    mode: 'regenerate',
    section: 'summary',
    progress: { done: 0, total: 1, current: 'summary' },
    repairs: 0,
    prose_failures: [],
    error: null,
    started_at: Date.now() / 1000 - 5,
    finished_at: null,
    profile_id: 'anthropic-default',
    model: 'claude-sonnet',
    ...over,
  }
}

const UNBOUND: ReportTemplateState = { template_file_id: null, mode: null, language: null, outline: null, plan: null }

const OUTLINE: TemplateOutline = {
  mode: 'untagged',
  language: 'de',
  headings: [
    { index: 0, level: 0, text: 'Bericht', style: 'Title', is_body_start: false },
    { index: 5, level: 1, text: 'Zusammenfassung', style: 'Heading 1', is_body_start: true },
  ],
  tags: [],
  placeholders: [],
  tables: [],
  header_text: '',
  footer_text: '',
  body_start_index: 5,
  n_paragraphs: 16,
  has_toc: true,
  unsupported: [],
}

const TEMPLATE_UPLOAD: UploadMeta = {
  schema_version: 1, file_id: 'f1', filename: 'corporate.docx', mime: 'application/x', size: 1, sha256: 'a',
  kind: 'report_template', uploaded_at: 1_790_000_000, blob_ready: true, version: 1,
}

/** A toast argument as text: a string, or the JSX of a refusal with its link. */
const toastText = (arg: unknown): string =>
  typeof arg === 'string' ? arg : renderToStaticMarkup(arg as React.ReactElement).replace(/<[^>]*>/g, '')

beforeEach(() => {
  api.getReport.mockReset().mockResolvedValue(FIXTURE)
  api.listReportComments.mockReset().mockResolvedValue(COMMENTS_EMPTY)
  api.addReportComment.mockReset()
  api.exportReport.mockReset()
  api.getGenerateStatus.mockReset().mockResolvedValue(null)
  api.regenerateSection.mockReset().mockResolvedValue({ status: 'running', report_id: REPORT_ID, version: 1 })
  api.abortGenerate.mockReset().mockResolvedValue({ status: 'running', aborting: true })
  api.getReportTemplate.mockReset().mockResolvedValue(UNBOUND)
  api.setReportTemplate.mockReset()
  api.putMappingPlan.mockReset()
  api.proposeMappingPlan.mockReset()
  api.getReportCapabilities.mockReset().mockResolvedValue({ pdf: false })
  api.getVersionDiff.mockReset()
  api.uploadRoundTrip.mockReset()
  uploads.listUploads.mockReset().mockResolvedValue([TEMPLATE_UPLOAD])
  uploads.uploadFile.mockReset()
  docx.renderAsync.mockReset().mockResolvedValue(undefined)
  toast.success.mockReset()
  toast.error.mockReset()
})

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
})

describe('ReportViewer', () => {
  it('renders every section in order with every block type', async () => {
    renderViewer()
    const sections = await screen.findAllByTestId('report-section')
    expect(sections.map(s => s.dataset.sectionId)).toEqual(['summary', 'frontier', 'gates'])

    // paragraph + bullets through ChatMarkdown (the bold survives)
    const summary = within(sections[0])
    expect(summary.getByText('2.4').tagName).toBe('MARK')
    expect(summary.getByText('Second point').tagName).toBe('LI')
    expect(summary.getByText('2.4').closest('strong')).not.toBeNull()

    // table_ref → a real table from doc.tables with its caption
    const table = within(sections[1]).getByRole('table')
    expect(within(table).getByText('Frontier points').tagName).toBe('CAPTION')
    expect(within(table).getAllByRole('columnheader').map(h => h.textContent))
      .toEqual(['Point', 'Cost (EUR)', 'ENS (‱)'])
    expect(within(table).getByText('1,250')).toBeTruthy()

    // figure_ref → <img> from the figure route with its caption
    const img = within(sections[1]).getByRole('img', { name: 'Frontier plot' }) as HTMLImageElement
    expect(img.getAttribute('src')).toBe(`/api/projects/Demo/reports/${REPORT_ID}/figures/frontier`)
    expect(within(sections[1]).getByText('Frontier plot', { selector: 'figcaption' })).toBeTruthy()

    // callouts: label + icon, never colour alone
    const gates = within(sections[2])
    expect(gates.getByTestId('callout-not_established').textContent).toContain('Not established')
    expect(gates.getByTestId('callout-disclosure').textContent).toContain('Disclosure')
    expect(gates.getByTestId('callout-gap').textContent).toContain('Evidence gap')
    expect(gates.getByText('Costs exclude shed cost.')).toBeTruthy()

    // field → label/value row
    expect(gates.getByText('Archetype')).toBeTruthy()
    expect(gates.getByText('strong_grid')).toBeTruthy()
  })

  it('marks unverified numbers with the evidence tooltip and leaves verified ones alone', async () => {
    renderViewer()
    const mark = await screen.findByText('2.4')
    expect(mark.tagName).toBe('MARK')
    expect(mark.getAttribute('title')).toBe('not found in the evidence')
    const sections = screen.getAllByTestId('report-section')
    expect(within(sections[0]).getByText(/1,250 EUR/).tagName).not.toBe('MARK')
    expect(within(sections[0]).queryByText('3.1')).toBeNull() // bullets are not split
  })

  it('shows the note of a not_established section, tagged as such', async () => {
    renderViewer()
    const sections = await screen.findAllByTestId('report-section')
    const gates = within(sections[2])
    expect(gates.getByTestId('section-status').textContent).toMatch(/not established/i)
    expect(gates.getByTestId('section-note').textContent).toBe('No MC certification ran in this session.')
    expect(within(sections[0]).queryByTestId('section-note')).toBeNull()
  })

  it('states a missing table id inline instead of rendering nothing', async () => {
    renderViewer()
    const sections = await screen.findAllByTestId('report-section')
    expect(within(sections[1]).getByTestId('table-missing').textContent)
      .toContain('t_missing')
  })

  it('exports the .docx through the API and hands the blob URL to an anchor download', async () => {
    api.exportReport.mockResolvedValueOnce({
      file_id: 'f1', filename: 'report_v1.docx', kind: 'agent_export', mime: 'application/x',
    })
    const clicked: HTMLAnchorElement[] = []
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) {
      clicked.push(this)
    })
    const user = userEvent.setup()
    renderViewer()
    await screen.findAllByTestId('report-section')
    await user.click(screen.getByTestId('report-export'))
    await waitFor(() => expect(api.exportReport).toHaveBeenCalledWith('Demo', REPORT_ID, { version: 1 }))
    await waitFor(() => expect(clicked).toHaveLength(1))
    expect(clicked[0].getAttribute('href')).toBe('/api/projects/Demo/uploads/f1/blob')
    expect(clicked[0].getAttribute('download')).toBe('report_v1.docx')
    expect(toast.success).toHaveBeenCalled()
  })

  it('surfaces an export refusal as a toast with the backend message', async () => {
    const { ReportsError } = await vi.importActual<typeof import('../../api/reports')>('../../api/reports')
    api.exportReport.mockRejectedValueOnce(new ReportsError(
      { error_kind: 'project_locked', message: "'Demo' is being edited by another user." }, 409,
    ))
    const user = userEvent.setup()
    renderViewer()
    await screen.findAllByTestId('report-section')
    await user.click(screen.getByTestId('report-export'))
    await waitFor(() => expect(toast.error).toHaveBeenCalled())
    expect(String(toast.error.mock.calls[0][0])).toContain('being edited by another user')
  })

  it('offers a version switcher only when there is more than one version, and refetches on change', async () => {
    renderViewer()
    await screen.findAllByTestId('report-section')
    expect(screen.queryByLabelText('Version')).toBeNull()
    cleanup()

    api.getReport.mockResolvedValue({ ...FIXTURE, version: 3 })
    const user = userEvent.setup()
    renderViewer({ ...META, latest_version: 3 })
    const select = await screen.findByLabelText('Version') as HTMLSelectElement
    expect(Array.from(select.options).map(o => o.value)).toEqual(['3', '2', '1'])
    await user.selectOptions(select, '2')
    await waitFor(() => expect(api.getReport).toHaveBeenLastCalledWith('Demo', REPORT_ID, 2))
  })

  it('lists only the latest 200 report versions', () => {
    renderViewer({ ...META, latest_version: 205 })
    const options = within(screen.getByRole('combobox', { name: 'Version' })).getAllByRole('option')
    expect(options).toHaveLength(200)
    expect(options[0]?.textContent).toBe('v205 (latest)')
    expect(options[199]?.textContent).toBe('v6')
    expect(screen.getByText('Older versions are kept. Only the latest 200 are listed.')).toBeTruthy()
  })

  it('uses sparse published versions and honors the explicit older-version flag', async () => {
    api.getReport.mockResolvedValue({ ...FIXTURE, version: 4 })
    renderViewer({ ...META, latest_version: 4, available_versions: [4, 1], has_older_versions: false })
    const select = await screen.findByLabelText('Version') as HTMLSelectElement
    expect(Array.from(select.options).map(o => o.value)).toEqual(['4', '1'])
    expect(screen.queryByText(/older versions are kept/i)).toBeNull()
    expect(screen.getByTestId('report-compare')).toBeTruthy()
  })

  it('shows the older-version notice when the server says older files exist', () => {
    renderViewer({ ...META, latest_version: 4, available_versions: [4, 1], has_older_versions: true })
    expect(screen.getByText('Older versions are kept. Only the latest 200 are listed.')).toBeTruthy()
  })

  it('shows a report_not_found refusal as text rather than a blank page', async () => {
    const { ReportsError } = await vi.importActual<typeof import('../../api/reports')>('../../api/reports')
    api.getReport.mockRejectedValue(new ReportsError(
      { error_kind: 'report_not_found', message: 'No such report (or version) in this project.' }, 404,
    ))
    renderViewer()
    expect((await screen.findByTestId('report-error')).textContent).toContain('No such report')
  })

  it('has a Back control that calls onBack', async () => {
    const user = userEvent.setup()
    const { onBack } = renderViewer()
    await screen.findAllByTestId('report-section')
    await user.click(screen.getByTestId('report-back'))
    expect(onBack).toHaveBeenCalledTimes(1)
  })
})

describe('ReportViewer — regenerate and evidence status (WP7b)', () => {
  it('opens a one-line instruction input per section and posts the regenerate request', async () => {
    const user = userEvent.setup()
    renderViewer()
    const sections = await screen.findAllByTestId('report-section')
    expect(screen.queryByTestId('regenerate-form')).toBeNull()
    await user.click(within(sections[0]).getByTestId('section-regenerate'))
    const form = within(sections[0]).getByTestId('regenerate-form')
    await user.type(within(form).getByLabelText('Instruction'), 'Shorter, please.')
    api.getGenerateStatus.mockResolvedValue(job())
    await user.click(within(form).getByTestId('regenerate-submit'))
    await waitFor(() => expect(api.regenerateSection).toHaveBeenCalledWith(
      'Demo', REPORT_ID, 'summary', { instruction: 'Shorter, please.' },
    ))
    // while the job runs the strip shows and the per-section control is disabled
    const strip = await screen.findByTestId('report-job-strip')
    expect(strip.textContent).toContain('Executive summary')
    expect((within(sections[1]).getByTestId('section-regenerate') as HTMLButtonElement).disabled).toBe(true)
  })

  it('after the job is done, refetches and switches to the new latest version', async () => {
    api.getGenerateStatus.mockResolvedValue(null)
    api.getReport.mockResolvedValue({ ...FIXTURE, version: 2 })
    const user = userEvent.setup()
    const { rerender } = renderViewer({ ...META, latest_version: 2 })
    // the user is looking at v1 explicitly
    await user.selectOptions(await screen.findByLabelText('Version'), '1')
    await waitFor(() => expect(api.getReport).toHaveBeenLastCalledWith('Demo', REPORT_ID, 1))

    const sections = await screen.findAllByTestId('report-section')
    await user.click(within(sections[0]).getByTestId('section-regenerate'))
    api.getGenerateStatus
      .mockResolvedValueOnce(job())
      .mockResolvedValue(job({ status: 'done', version: 3, progress: { done: 1, total: 1, current: null } }))
    await user.click(within(sections[0]).getByTestId('regenerate-submit'))
    await waitFor(() => expect(api.regenerateSection).toHaveBeenCalled())
    await screen.findByTestId('report-job-strip')
    // the backend holds v3 by the time the record says done
    api.getReport.mockResolvedValue({ ...FIXTURE, version: 3 })
    await waitFor(() => expect(screen.queryByTestId('report-job-strip')).toBeNull(), { timeout: 4000 })
    // the list refresh (the panel's job) hands the viewer the bumped meta
    rerender({ ...META, latest_version: 3 })
    await waitFor(() => expect(api.getReport).toHaveBeenLastCalledWith('Demo', REPORT_ID, undefined))
    await waitFor(() => expect((screen.getByLabelText('Version') as HTMLSelectElement).value).toBe('3'))
    expect(await screen.findByText('v3')).toBeTruthy()
  })

  it('toasts the job refusal copy when regenerate is refused', async () => {
    const { ReportsError } = await vi.importActual<typeof import('../../api/reports')>('../../api/reports')
    api.regenerateSection.mockRejectedValue(new ReportsError(
      { error_kind: 'missing_api_key', message: 'no key' }, 400,
    ))
    const user = userEvent.setup()
    renderViewer()
    const sections = await screen.findAllByTestId('report-section')
    await user.click(within(sections[0]).getByTestId('section-regenerate'))
    await user.click(within(sections[0]).getByTestId('regenerate-submit'))
    await waitFor(() => expect(toast.error).toHaveBeenCalled())
    expect(toastText(toast.error.mock.calls[0][0])).toMatch(/needs an LLM profile with a key.*Add an LLM profile/i)
  })

  it('shows "evidence changed since v{N}" when the document hash differs from the current evidence hash', async () => {
    renderViewer(META, { currentEvidenceHash: 'cafebabe' })
    const badge = await screen.findByTestId('evidence-changed')
    expect(badge.textContent).toMatch(/evidence changed since v1/i)
  })

  it('shows no evidence badge when the hashes match or no current hash is known', async () => {
    renderViewer(META, { currentEvidenceHash: 'deadbeef' })
    await screen.findAllByTestId('report-section')
    expect(screen.queryByTestId('evidence-changed')).toBeNull()
    cleanup()
    renderViewer(META)
    await screen.findAllByTestId('report-section')
    expect(screen.queryByTestId('evidence-changed')).toBeNull()
  })
})

describe('ReportViewer — templates and the export preview (WP11)', () => {
  it('shows the template picker in the header and names the built-in default on the export button when unbound', async () => {
    renderViewer()
    await screen.findAllByTestId('report-section')
    expect(await screen.findByLabelText('Template')).toBeTruthy()
    await waitFor(() => expect(api.getReportTemplate).toHaveBeenCalledWith('Demo', REPORT_ID))
    const button = screen.getByTestId('report-export')
    await waitFor(() => expect(button.textContent).toMatch(/built-in default/i))
    expect(screen.queryByTestId('template-outline')).toBeNull()
    expect(screen.queryByTestId('mapping-table')).toBeNull()
  })

  it('names the bound template on the export button, shows its outline, and the plan editor for an untagged one', async () => {
    api.getReportTemplate.mockResolvedValue({
      template_file_id: 'f1', mode: 'untagged', language: 'de', outline: OUTLINE, plan: null,
    })
    renderViewer()
    await screen.findAllByTestId('report-section')
    await waitFor(() => expect(screen.getByTestId('report-export').textContent).toContain('corporate.docx'))
    expect((await screen.findByTestId('template-outline')).textContent).toMatch(/16 paragraphs/)
    const table = await screen.findByTestId('mapping-table')
    expect(within(table).getAllByTestId(/^mapping-row-/)).toHaveLength(2)
    // the editor's multi-select offers the open document's sections
    const multi = within(table).getByLabelText('Sections for heading 5') as HTMLSelectElement
    expect(Array.from(multi.options).map(o => o.value)).toEqual(['summary', 'frontier', 'gates'])
  })

  it('shows no plan editor for a tagged template', async () => {
    api.getReportTemplate.mockResolvedValue({
      template_file_id: 'f1', mode: 'tagged', language: 'en',
      outline: { ...OUTLINE, mode: 'tagged', language: 'en' }, plan: null,
    })
    renderViewer()
    await screen.findByTestId('template-outline')
    expect(screen.queryByTestId('mapping-table')).toBeNull()
  })

  it('after an export, keeps the upload and offers Preview (docx-preview) and Download', async () => {
    api.exportReport.mockResolvedValue({
      file_id: 'f7', filename: 'report_v1.docx', kind: 'agent_export', mime: 'application/x',
    })
    const clicked: HTMLAnchorElement[] = []
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) {
      clicked.push(this)
    })
    const fetchMock = vi.fn<typeof fetch>().mockResolvedValue(new Response(new Uint8Array([1]), { status: 200 }))
    vi.stubGlobal('fetch', fetchMock)
    const user = userEvent.setup()
    renderViewer()
    await screen.findAllByTestId('report-section')
    expect(screen.queryByTestId('export-preview-panel')).toBeNull()
    await user.click(screen.getByTestId('report-export'))
    const panel = await screen.findByTestId('export-preview-panel')
    expect(panel.textContent).toMatch(/preview of the exported file/i)
    expect(panel.textContent).toContain('report_v1.docx')
    expect(clicked).toHaveLength(1) // the download anchor, as before
    // collapsed until asked: no render yet
    expect(docx.renderAsync).not.toHaveBeenCalled()
    await user.click(within(panel).getByTestId('export-preview-toggle'))
    await waitFor(() => expect(docx.renderAsync).toHaveBeenCalledTimes(1))
    expect(fetchMock).toHaveBeenCalledWith('/api/projects/Demo/uploads/f7/blob')
    expect(within(panel).getByTestId('docx-preview-container')).toBeTruthy()
    await user.click(within(panel).getByTestId('export-download'))
    expect(clicked).toHaveLength(2)
    expect(clicked[1].getAttribute('href')).toBe('/api/projects/Demo/uploads/f7/blob')
    vi.unstubAllGlobals()
  })

  it('toasts the template copy when a templated export is refused (tagged_render_error)', async () => {
    const { ReportsError } = await vi.importActual<typeof import('../../api/reports')>('../../api/reports')
    api.exportReport.mockRejectedValueOnce(new ReportsError(
      { error_kind: 'tagged_render_error', message: "unknown name 'fields.nope'" }, 400,
    ))
    const user = userEvent.setup()
    renderViewer()
    await screen.findAllByTestId('report-section')
    await user.click(screen.getByTestId('report-export'))
    await waitFor(() => expect(toast.error).toHaveBeenCalled())
    expect(toastText(toast.error.mock.calls[0][0])).toMatch(/tags could not be rendered.*fields\.nope/)
    expect(screen.queryByTestId('export-preview-panel')).toBeNull()
  })

  it('a finished mapping job is a toast, not a version switch', async () => {
    api.getReportTemplate.mockResolvedValue({
      template_file_id: 'f1', mode: 'untagged', language: 'de', outline: OUTLINE, plan: null,
    })
    api.proposeMappingPlan.mockResolvedValue({ status: 'running', report_id: REPORT_ID })
    api.getGenerateStatus
      .mockResolvedValueOnce(null)
      .mockResolvedValueOnce(job({ mode: 'mapping', section: null, progress: { done: 0, total: 1, current: null } }))
      .mockResolvedValue(job({ mode: 'mapping', section: null, status: 'done', progress: { done: 1, total: 1, current: null } }))
    const user = userEvent.setup()
    renderViewer()
    await screen.findByTestId('mapping-table')
    await user.click(screen.getByTestId('mapping-propose'))
    await waitFor(() => expect(api.proposeMappingPlan).toHaveBeenCalledWith('Demo', REPORT_ID, { language: 'de' }))
    // exactly one strip (the editor's), saying what runs
    const strips = await screen.findAllByTestId('report-job-strip')
    expect(strips).toHaveLength(1)
    expect(strips[0].textContent).toMatch(/proposing the mapping plan/i)
    await waitFor(() => expect(toast.success).toHaveBeenCalled(), { timeout: 4000 })
    expect(String(toast.success.mock.calls[0][0])).toMatch(/mapping plan proposed/i)
    await waitFor(() => expect(api.getReportTemplate).toHaveBeenCalledTimes(2))
    expect(api.getReport).toHaveBeenLastCalledWith('Demo', REPORT_ID, undefined)
  })
})

// ── WP14: the round trip, the version diff and the PDF button ───────────────

const ROUNDTRIP: RoundTripResponse = {
  report_id: REPORT_ID,
  version: 2,
  template_file_id: 'f9',
  result: {
    sections: [
      { section_id: 'summary', heading: 'Executive summary', blocks: [], changed: true, comments: ['Shorter.'] },
    ],
    unmatched: [],
    comments_global: [],
    accepted_tracked_changes: 1,
  },
}

describe('ReportViewer — round trip, diff and PDF (WP14)', () => {
  it('hides the PDF button when the backend cannot convert and says why on the .docx button', async () => {
    renderViewer()
    await screen.findAllByTestId('report-section')
    await waitFor(() => expect(api.getReportCapabilities).toHaveBeenCalledWith('Demo'))
    expect(screen.queryByTestId('report-export-pdf')).toBeNull()
    await waitFor(() => expect(screen.getByTestId('report-export').getAttribute('title')).toMatch(/PDF export needs LibreOffice on the server/))
  })

  it('shows "Export PDF" when the capability is there and downloads the PDF through the export route with format=pdf', async () => {
    api.getReportCapabilities.mockResolvedValue({ pdf: true })
    api.exportReport.mockResolvedValue({
      file_id: 'f2', filename: 'report_v1.pdf', kind: 'agent_export', mime: 'application/pdf',
    })
    const clicked: HTMLAnchorElement[] = []
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) {
      clicked.push(this)
    })
    const user = userEvent.setup()
    renderViewer()
    await screen.findAllByTestId('report-section')
    const pdf = await screen.findByTestId('report-export-pdf')
    expect(pdf.textContent).toMatch(/export pdf/i)
    expect(screen.getByTestId('report-export').getAttribute('title')).not.toMatch(/LibreOffice/)
    await user.click(pdf)
    await waitFor(() => expect(api.exportReport).toHaveBeenCalledWith('Demo', REPORT_ID, { version: 1, format: 'pdf' }))
    await waitFor(() => expect(clicked).toHaveLength(1))
    expect(clicked[0].getAttribute('href')).toBe('/api/projects/Demo/uploads/f2/blob')
    expect(clicked[0].getAttribute('download')).toBe('report_v1.pdf')
    expect(toast.success).toHaveBeenCalled()
    // a PDF is not previewed with docx-preview
    expect(screen.queryByTestId('export-preview-panel')).toBeNull()
  })

  it('toasts pdf_not_available and pdf_conversion_failed with their message', async () => {
    const { ReportsError } = await vi.importActual<typeof import('../../api/reports')>('../../api/reports')
    api.getReportCapabilities.mockResolvedValue({ pdf: true })
    api.exportReport
      .mockRejectedValueOnce(new ReportsError({ error_kind: 'pdf_not_available', message: 'soffice is not on PATH' }, 501))
      .mockRejectedValueOnce(new ReportsError({ error_kind: 'pdf_conversion_failed', message: 'soffice exited 1: boom' }, 500))
    const user = userEvent.setup()
    renderViewer()
    const pdf = await screen.findByTestId('report-export-pdf')
    await user.click(pdf)
    await waitFor(() => expect(toast.error).toHaveBeenCalledTimes(1))
    expect(toastText(toast.error.mock.calls[0][0])).toMatch(/LibreOffice.*soffice is not on PATH/)
    await user.click(pdf)
    await waitFor(() => expect(toast.error).toHaveBeenCalledTimes(2))
    expect(String(toast.error.mock.calls[1][0])).toMatch(/PDF conversion failed.*soffice exited 1: boom/)
  })

  it('offers "Compare…" next to the version switcher and opens the diff of previous → latest', async () => {
    api.getReport.mockResolvedValue({ ...FIXTURE, version: 3 })
    api.getVersionDiff.mockResolvedValue({
      a: 2, b: 3,
      sections: [{ section_id: 'summary', heading: 'Executive summary', change: 'changed', source_a: 'llm', source_b: 'user_edit', pending_instruction: null, comments: [] }],
    })
    const user = userEvent.setup()
    renderViewer({ ...META, latest_version: 3 })
    await screen.findAllByTestId('report-section')
    expect(screen.queryByTestId('version-diff')).toBeNull()
    await user.click(screen.getByTestId('report-compare'))
    const view = await screen.findByTestId('version-diff')
    await waitFor(() => expect(api.getVersionDiff).toHaveBeenCalledWith('Demo', REPORT_ID, 2, 3))
    expect(within(view).getByTestId('diff-row-summary').dataset.change).toBe('changed')
    await user.click(within(view).getByTestId('version-diff-close'))
    expect(screen.queryByTestId('version-diff')).toBeNull()
  })

  it('has no Compare control with a single version', async () => {
    renderViewer()
    await screen.findAllByTestId('report-section')
    expect(screen.queryByTestId('report-compare')).toBeNull()
  })

  it('uploads an edited copy through the panel, then switches to the merged version', async () => {
    api.uploadRoundTrip.mockResolvedValue(ROUNDTRIP)
    api.getReport.mockResolvedValue({ ...FIXTURE, version: 2 })
    const user = userEvent.setup({ applyAccept: false })
    const { rerender } = renderViewer({ ...META, latest_version: 2 })
    // the user is looking at v1 explicitly
    await user.selectOptions(await screen.findByLabelText('Version'), '1')
    await waitFor(() => expect(api.getReport).toHaveBeenLastCalledWith('Demo', REPORT_ID, 1))
    const file = new File(['PK'], 'edited.docx')
    await user.upload(screen.getByTestId('roundtrip-file-input'), file)
    await waitFor(() => expect(api.uploadRoundTrip).toHaveBeenCalledWith('Demo', REPORT_ID, file, true))
    expect((await screen.findByTestId('roundtrip-result')).textContent).toMatch(/v2/)
    // the merged version is the latest: the viewer re-reads it and the template binding
    await waitFor(() => expect(api.getReport).toHaveBeenLastCalledWith('Demo', REPORT_ID, undefined))
    await waitFor(() => expect(api.getReportTemplate).toHaveBeenCalledTimes(2))
    rerender({ ...META, latest_version: 2 })
    await waitFor(() => expect((screen.getByLabelText('Version') as HTMLSelectElement).value).toBe('2'))
  })

  it('"Regenerate with this" on a merge comment posts a regenerate with no instruction (the pending one is used)', async () => {
    api.uploadRoundTrip.mockResolvedValue(ROUNDTRIP)
    const user = userEvent.setup({ applyAccept: false })
    renderViewer()
    await screen.findAllByTestId('report-section')
    await user.upload(screen.getByTestId('roundtrip-file-input'), new File(['PK'], 'edited.docx'))
    const result = await screen.findByTestId('roundtrip-result')
    api.getGenerateStatus.mockResolvedValue(job())
    await user.click(within(result).getByRole('button', { name: /regenerate with this/i }))
    await waitFor(() => expect(api.regenerateSection).toHaveBeenCalledWith('Demo', REPORT_ID, 'summary', {}))
    await screen.findByTestId('report-job-strip')
  })

  it('a section with a pending instruction offers the same button on its card', async () => {
    api.getReport.mockResolvedValue({
      ...FIXTURE,
      sections: [{ ...FIXTURE.sections[0], source: 'user_edit', pending_instruction: 'Shorter.', comments: ['Shorter.'] }, ...FIXTURE.sections.slice(1)],
    })
    const user = userEvent.setup()
    renderViewer()
    const sections = await screen.findAllByTestId('report-section')
    expect(within(sections[0]).getByTestId('section-edited').textContent).toMatch(/edited by you/i)
    await user.click(within(within(sections[0]).getByTestId('section-pending')).getByRole('button', { name: /regenerate with this/i }))
    await waitFor(() => expect(api.regenerateSection).toHaveBeenCalledWith('Demo', REPORT_ID, 'summary', {}))
  })
})

describe('ReportViewer — report comments (07g)', () => {
  it('offers Comment… on sections with an editable part, on the latest version only', async () => {
    renderViewer()
    const sections = await screen.findAllByTestId('report-section')
    const byId = (id: string) => sections.find(s => s.getAttribute('data-section-id') === id)!
    await waitFor(() => expect(within(byId('summary')).getByTestId('section-comment')).toBeTruthy())
    // Callouts and a field only: nothing a revision can edit, so no button.
    expect(within(byId('gates')).queryByTestId('section-comment')).toBeNull()
  })

  it('posts against the digest it read, and on a stale base keeps the text and reloads', async () => {
    const { ReportsError } = await vi.importActual<typeof import('../../api/reports')>('../../api/reports')
    api.addReportComment.mockRejectedValueOnce(new ReportsError(
      { error_kind: 'revision_stale_base', message: 'changed' }, 409))
    const user = userEvent.setup()
    renderViewer()
    await user.click((await screen.findAllByTestId('section-comment'))[0])
    await user.type(screen.getByTestId('comment-text'), 'Lead with the cost.')
    await user.click(screen.getByTestId('comment-submit'))
    await waitFor(() => expect(api.addReportComment).toHaveBeenCalledWith(
      'Demo', REPORT_ID, 'Lead with the cost.', expect.objectContaining({ section_id: expect.any(String) }), 'd1'))
    expect((await screen.findByTestId('comment-refusal')).textContent).toMatch(/changed after you opened it/)
    // The reload brings a real new version: the comments read again under a new key.
    let release!: () => void
    const gate = new Promise<void>(r => { release = r })
    api.getReport.mockResolvedValue({ ...FIXTURE, version: 2 })
    api.listReportComments.mockImplementation(() => gate.then(() => ({ ...COMMENTS_EMPTY, latest_version: 2, digest: 'd2' })))
    await user.click(screen.getByTestId('comment-reload'))
    await waitFor(() => expect(screen.getByText('v2')).toBeTruthy())
    release()
    const box = await screen.findByTestId('comment-text') as HTMLTextAreaElement
    expect(box.value).toBe('Lead with the cost.')
    api.addReportComment.mockResolvedValueOnce({})
    await user.click(screen.getByTestId('comment-submit'))
    await waitFor(() => expect(api.addReportComment).toHaveBeenLastCalledWith(
      'Demo', REPORT_ID, 'Lead with the cost.', expect.anything(), 'd2'))
  })

  it('on an older version says comments go on the latest, and the line switches to it', async () => {
    const user = userEvent.setup()
    api.getReport.mockImplementation((_p: string, _id: string, v?: number) =>
      Promise.resolve({ ...FIXTURE, version: v ?? 3 }))
    api.listReportComments.mockResolvedValue({ ...COMMENTS_EMPTY, latest_version: 3 })
    renderViewer({ ...META, latest_version: 3 })
    await user.selectOptions(await screen.findByLabelText('Version'), '2')
    const line = await screen.findByTestId('comments-latest-only')
    expect(line.textContent).toBe('Comments go on the latest version (v3) ›')
    await waitFor(() => expect(screen.queryAllByTestId('section-comment')).toHaveLength(0))
    await user.click(line)
    await waitFor(() => expect(screen.queryByTestId('comments-latest-only')).toBeNull())
  })
})
