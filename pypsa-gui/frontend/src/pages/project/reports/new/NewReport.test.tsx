// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { getChatHealth } from '../../../../api/chat'
import * as api from '../../../../api/reports'
import { useUIStore } from '../../../../store/uiStore'
import { REPORT_JOB_KEY, REPORTS_LIST_KEY } from '../../../reports/useReportJob'
import { NewReport } from './NewReport'
import { reportsText as text } from '../../../../texts/pages/reports'

vi.mock('../../../../api/reports', { spy: true })
vi.mock('../../../../api/chat', () => ({ getChatHealth: vi.fn() }))

const project = 'Example project'
const running: api.ReportJobRecord = {
  report_id: 'example', mode: 'generate', version: null, status: 'running', section: null,
  progress: { done: 1, total: 3, current: '<b>Example section</b>' },
  repairs: 0, prose_failures: [], error: null, started_at: 1798718400, finished_at: null,
  profile_id: 'example', model: 'Example model',
}

function mount(props: Partial<Parameters<typeof NewReport>[0]> = {}, client = new QueryClient()) {
  const onOpen = vi.fn()
  const onEdited = vi.fn()
  const view = render(<QueryClientProvider client={client}>
    <NewReport projectId={project} result="current" {...{ onOpen, onEdited }} {...props} />
  </QueryClientProvider>)
  return { ...view, client, onOpen, onEdited }
}

function click(name: string, role = 'button') {
  fireEvent.click(screen.getByRole(role, { name }))
}

async function written() {
  await waitFor(() => expect(screen.getByRole('button', { name: 'Make a report' }).hasAttribute('aria-disabled')).toBe(false))
  click('Make a report')
  click('Written report', 'radio')
  await screen.findByLabelText('Readers')
}

beforeEach(() => {
  vi.resetAllMocks()
  useUIStore.setState({ currentProject: project, readOnlyReason: 'writable', projectMismatch: null })
  vi.mocked(api.getGenerateStatus).mockResolvedValue(null)
  vi.mocked(getChatHealth).mockResolvedValue({ chat_ready: true } as Awaited<ReturnType<typeof getChatHealth>>)
})

describe('new project report', () => {
  it('explains a missing calculation beside the unavailable action', async () => {
    mount({ result: 'missing' })
    await screen.findByText('Run a study before making a report.')
    click('Make a report')
    expect(screen.queryByRole('dialog')).toBeNull()
    expect(api.createEvidenceOnlyReport).not.toHaveBeenCalled()
  })

  it('warns before starting from old results and prevents a double launch', async () => {
    let finish!: (out: Awaited<ReturnType<typeof api.createEvidenceOnlyReport>>) => void
    vi.mocked(api.createEvidenceOnlyReport).mockReturnValue(new Promise(resolve => { finish = resolve }))
    const { onEdited, onOpen } = mount({ result: 'outOfDate' })
    await waitFor(() => expect(screen.getByRole('button', { name: 'Make a report' }).hasAttribute('aria-disabled')).toBe(false))
    click('Make a report')
    expect(screen.getByText('This report uses results from an out-of-date calculation.')).toBeTruthy()
    const make = screen.getByRole('button', { name: 'Make the report' })
    act(() => { make.click(); make.click() })
    expect(api.createEvidenceOnlyReport).toHaveBeenCalledTimes(1)
    finish({ report_id: 'example' } as Awaited<ReturnType<typeof api.createEvidenceOnlyReport>>)
    await screen.findByText('Report made')
    expect(onEdited).toHaveBeenCalledTimes(1)
    click('Open')
    expect(onOpen).toHaveBeenCalledWith('example')
  })

  it('offers Settings for a missing writing model', async () => {
    vi.mocked(getChatHealth).mockResolvedValue({ chat_ready: false } as Awaited<ReturnType<typeof getChatHealth>>)
    mount()
    await written()
    const make = await screen.findByRole('button', { name: 'Make the report' })
    await waitFor(() => expect(make.getAttribute('aria-disabled')).toBe('true'))
    expect(screen.getByRole('button', { name: text.modelSettings })).toBeTruthy()
    click('Make the report')
    expect(api.generateReport).not.toHaveBeenCalled()
  })

  it('passes written choices on retry after a start refusal', async () => {
    vi.mocked(api.generateReport)
      .mockRejectedValueOnce(new api.ReportsError({ error_kind: 'report_job_in_flight', message: 'Example refusal' }, 409))
      .mockResolvedValueOnce({ report_id: 'example', status: 'running' })
    mount()
    await written()
    fireEvent.change(screen.getByLabelText('Style'), { target: { value: 'Example style' } })
    fireEvent.change(screen.getByLabelText('Readers'), { target: { value: 'Example readers' } })
    await waitFor(() => expect(screen.getByRole('button', { name: 'Make the report' }).hasAttribute('aria-disabled')).toBe(false))
    click('Make the report')
    await screen.findByText('A report is already being written. Try again when it finishes.')
    await waitFor(() => expect(screen.getByRole('button', { name: 'Try again' }).hasAttribute('aria-disabled')).toBe(false))
    vi.mocked(api.getGenerateStatus).mockResolvedValue(running)
    click('Try again')
    await screen.findByText('Writing the report')
    expect(api.generateReport).toHaveBeenNthCalledWith(2, project, { language: 'en', instruction: 'Style: Example style\nReaders: Example readers' })
  })

  it('rechecks the caller’s job on a busy refusal and prevents retry while it is running', async () => {
    vi.mocked(api.generateReport).mockImplementation(async () => {
      vi.mocked(api.getGenerateStatus).mockResolvedValue(running)
      throw new api.ReportsError({ error_kind: 'report_job_in_flight', message: 'Example refusal' }, 409)
    })
    const client = new QueryClient()
    client.setQueryData(REPORT_JOB_KEY(project), null)
    mount({}, client)
    await written()
    await waitFor(() => expect(screen.getByRole('button', { name: 'Make the report' }).hasAttribute('aria-disabled')).toBe(false))
    click('Make the report')
    await screen.findByText('Writing the report')
    expect(screen.getByRole('button', { name: 'Try again' }).getAttribute('aria-disabled')).toBe('true')
    expect(api.generateReport).toHaveBeenCalledTimes(1)
  })

  it('finds a running job after returning, stops it, and shows partial progress', async () => {
    vi.mocked(api.getGenerateStatus).mockResolvedValue(running)
    const initial = mount()
    await screen.findByText('Writing the report')
    initial.unmount()
    const { client, onOpen } = mount({}, initial.client)
    expect(await screen.findByText(/<b>Example section<\/b>/)).toBeTruthy()
    expect(screen.getByRole('progressbar').getAttribute('value')).toBe('33')
    vi.mocked(api.abortGenerate).mockImplementation(async () => {
      vi.mocked(api.getGenerateStatus).mockResolvedValue({ ...running, status: 'aborted', version: 1 })
      return { status: 'aborted', aborting: false }
    })
    click('Stop')
    await screen.findByText('Report stopped')
    expect(api.abortGenerate).toHaveBeenCalledWith(project)
    click('Open')
    expect(onOpen).toHaveBeenCalledWith('example')
    expect(client.getQueryState(REPORTS_LIST_KEY(project))).toBeUndefined()
  })

  it('shows success and names the sections the writer could not write', async () => {
    vi.mocked(api.getGenerateStatus).mockResolvedValue(running)
    const { client, onEdited } = mount()
    await screen.findByText('Writing the report')
    await act(async () => client.setQueryData(REPORT_JOB_KEY(project), {
      ...running, status: 'done', version: 1,
      prose_failures: [{ section_id: 'executive_summary', reason: '<i>Example evidence refusal</i>', repairs: 1 }],
    }))
    await screen.findByText('Report written')
    expect(screen.getByText('<i>Example evidence refusal</i>')).toBeTruthy()
    expect(document.querySelector('i')).toBeNull()
    expect(onEdited).toHaveBeenCalledTimes(1)
  })

  it('refreshes evidence and the list if the job is already done on its first status read', async () => {
    const client = new QueryClient()
    const list = REPORTS_LIST_KEY(project)
    client.setQueryData(list, [])
    vi.mocked(api.generateReport).mockImplementation(async () => {
      vi.mocked(api.getGenerateStatus).mockResolvedValue({ ...running, status: 'done', version: 1 })
      return { report_id: running.report_id, status: 'running' }
    })
    const { onEdited } = mount({}, client)
    await written()
    await waitFor(() => expect(screen.getByRole('button', { name: 'Make the report' }).hasAttribute('aria-disabled')).toBe(false))
    click('Make the report')
    await screen.findByText('Report written')
    expect(client.getQueryState(list)?.isInvalidated).toBe(true)
    expect(onEdited).toHaveBeenCalledTimes(1)
  })

  it('allows a new report after the server says its previous job was interrupted', async () => {
    vi.mocked(api.getGenerateStatus).mockRejectedValue(new api.ReportsError({
      error_kind: 'report_interrupted', message: 'Example report interrupted by a restart.',
    }, 409))
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    await expect(client.fetchQuery({
      queryKey: REPORT_JOB_KEY(project), queryFn: () => api.getGenerateStatus(project),
    })).rejects.toBeInstanceOf(api.ReportsError)
    mount({}, client)
    await screen.findByText('Example report interrupted by a restart.')
    click('Try again')
    expect(screen.getByRole('dialog')).toBeTruthy()
  })

  it('replaces cached progress with a retry when a running report is interrupted', async () => {
    vi.mocked(api.getGenerateStatus).mockResolvedValue(running)
    const { client } = mount()
    await screen.findByText('Writing the report')
    vi.mocked(api.getGenerateStatus).mockRejectedValue(new api.ReportsError({
      error_kind: 'report_interrupted', message: 'The running report was interrupted.',
    }, 409))
    await act(async () => { await client.refetchQueries({ queryKey: REPORT_JOB_KEY(project) }) })
    await screen.findByText('The running report was interrupted.')
    expect(screen.queryByRole('progressbar')).toBeNull()
    expect(screen.queryByRole('button', { name: 'Stop' })).toBeNull()
    click('Try again')
    await screen.findByRole('dialog')
    await waitFor(() => expect(screen.getByRole('button', { name: 'Make the report' }).hasAttribute('aria-disabled')).toBe(false))
  })

  it('allows retry when a new job is interrupted after a previous report was made', async () => {
    vi.mocked(api.createEvidenceOnlyReport).mockResolvedValue(
      { report_id: 'earlier' } as Awaited<ReturnType<typeof api.createEvidenceOnlyReport>>,
    )
    const client = new QueryClient()
    client.setQueryData(REPORT_JOB_KEY(project), null)
    mount({}, client)
    click('Make a report')
    click('Make the report')
    await screen.findByText('Report made')
    vi.mocked(api.getGenerateStatus).mockResolvedValue(running)
    await act(async () => { client.setQueryData(REPORT_JOB_KEY(project), running) })
    await screen.findByText('Writing the report')
    vi.mocked(api.getGenerateStatus).mockRejectedValue(new api.ReportsError({
      error_kind: 'report_interrupted', message: 'The running report was interrupted.',
    }, 409))
    await act(async () => { await client.refetchQueries({ queryKey: REPORT_JOB_KEY(project) }) })
    await screen.findByText('The running report was interrupted.')
    expect(screen.queryByRole('progressbar')).toBeNull()
    expect(screen.queryByRole('button', { name: 'Stop' })).toBeNull()
    click('Try again')
    await screen.findByRole('dialog')
    await waitFor(() => expect(screen.getByRole('button', { name: 'Make the report' }).hasAttribute('aria-disabled')).toBe(false))
  })

  it('shows the failure reason and retry without an Open action', async () => {
    vi.mocked(api.getGenerateStatus).mockResolvedValue({ ...running, status: 'failed', error: 'Example writing failure' })
    mount()
    await screen.findByText('Example writing failure')
    expect(screen.queryByText('Report written')).toBeNull()
    expect(screen.queryByRole('button', { name: 'Open' })).toBeNull()
    click('Try again')
    expect(screen.getByRole('dialog')).toBeTruthy()
  })
})
