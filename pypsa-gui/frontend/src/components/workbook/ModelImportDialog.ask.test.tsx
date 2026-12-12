// "Ask the assistant about these gaps" in the model-import preview (project-io 05 S3;
// UX U1, U2, U5): shown only when chat is ready, the sha rides in ui_context, the dock
// shares the dialog's focus trap, and an expired preview says so in the dialog.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { modelImportApi, type ModelPreview } from '../../api/modelImport'
import { projectsApi } from '../../api/projects'
import { useChatReadiness } from '../../hooks/useChatProfiles'
import { useUIStore } from '../../store/uiStore'
import { useChatStore } from '../../store/chatStore'
import { buildUiContext } from '../../utils/uiContext'
import { ASK_EXPIRED, ASK_LABEL, ASK_SEED, ASK_UNCHECKED, ModelImportDialog } from './ModelImportDialog'

vi.mock('../../api/modelImport', async (orig) => {
  const actual = await orig<typeof import('../../api/modelImport')>()
  return { ...actual, modelImportApi: { formats: vi.fn(), preview: vi.fn(), import: vi.fn(), readPreview: vi.fn() } }
})
vi.mock('../../api/projects', () => ({ projectsApi: { list: vi.fn(), importBundle: vi.fn() }, bundleErrorMessage: vi.fn() }))
vi.mock('../../hooks/useChatProfiles', () => ({ useChatReadiness: vi.fn() }))
vi.mock('react-hot-toast', () => ({ default: { error: vi.fn(), success: vi.fn() } }))

const SHA = 'b'.repeat(64)
const FILE = new File(['x'], 'case14.raw')
const preview = (): ModelPreview => ({
  sha256: SHA, format: 'psse', format_label: 'PSS/E RAW', suggested_name: 'case14', files: ['case14.raw'],
  bus_count: 14, snapshot_count: 1, counts: { Buses: 14 },
  unmapped: [{ source_item: 'Area 1', reason: 'areas are not modelled' }], assumed: [], warnings: [],
  suggestions: [], stored_files: [],
})
const ready = (value: boolean | null) =>
  vi.mocked(useChatReadiness).mockReturnValue({ ready: value, effectiveProfileId: null, settled: true } as never)

const mount = () => {
  const onClose = vi.fn()
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const view = render(
    <QueryClientProvider client={qc}><ModelImportDialog initialFiles={[FILE]} onClose={onClose} /></QueryClientProvider>,
  )
  // The page's dock, after the dialog in tab order as in the app.
  render(<div data-testid="assistant-dock"><button type="button">Dock first</button><button type="button">Dock last</button></div>)
  return { user: userEvent.setup(), onClose, view }
}

beforeEach(() => {
  vi.mocked(modelImportApi.formats).mockResolvedValue([{ id: 'psse', label: 'PSS/E RAW', extensions: ['.raw'] }])
  vi.mocked(modelImportApi.preview).mockResolvedValue(preview())
  vi.mocked(modelImportApi.readPreview).mockResolvedValue(undefined)
  vi.mocked(projectsApi.list).mockResolvedValue([])
  useUIStore.setState({ assistantDockOpen: false, modelImportAskSha: null, modelImportRequest: { files: [FILE], id: 1 } })
  useChatStore.getState().seedComposer(null)
  ready(true)
})
afterEach(() => { cleanup(); vi.clearAllMocks() })

describe('ask the assistant about the import gaps', () => {
  it.each([false, null])('is hidden, not disabled, when chat is not ready (%s)', async (value) => {
    ready(value)
    mount()
    await screen.findByTestId('model-report')
    expect(screen.queryByTestId('model-ask-btn')).toBeNull()
  })

  it('is hidden when the preview has no gaps, assumptions, suggestions or warnings', async () => {
    vi.mocked(modelImportApi.preview).mockResolvedValue({ ...preview(), unmapped: [] })
    mount()
    await screen.findByTestId('model-report')
    expect(screen.queryByTestId('model-ask-btn')).toBeNull()
  })

  it.each([
    ['unmapped', { unmapped: [{ source_item: 'Area 1', reason: 'areas are not modelled' }] }],
    ['assumed', { unmapped: [], assumed: [{ asset: 'Bus 1', parameter: 'v_nom', value: 110, why: 'no base kV' }] }],
    ['warnings', { unmapped: [], warnings: ['2 lines have no rating'] }],
  ])('shows when the preview has %s rows', async (_kind, rows) => {
    vi.mocked(modelImportApi.preview).mockResolvedValue({ ...preview(), ...rows } as ModelPreview)
    mount()
    expect(await screen.findByTestId('model-ask-btn')).toBeTruthy()
  })

  it('an unreadable stored copy reads as unchecked, without repeating the link', async () => {
    vi.mocked(modelImportApi.readPreview).mockRejectedValue({
      response: { status: 409, data: { detail: { error_kind: 'import_preview_unreadable', message: "This preview's stored copy cannot be read. Preview again, then ask." } } },
    })
    const { user } = mount()
    await user.click(await screen.findByRole('button', { name: ASK_LABEL }))
    expect((await screen.findByTestId('model-ask-expired')).textContent).toBe(`${ASK_UNCHECKED}Preview again`)
  })

  it('opens the dock with a seeded question and puts only the sha in ui_context', async () => {
    const { user } = mount()
    await user.click(await screen.findByRole('button', { name: ASK_LABEL }))
    await waitFor(() => expect(useUIStore.getState().assistantDockOpen).toBe(true))
    expect(modelImportApi.readPreview).toHaveBeenCalledWith(SHA)
    expect(useUIStore.getState().modelImportAskSha).toBe(SHA)
    expect(useChatStore.getState().composerSeed).toBe(ASK_SEED)
    expect(buildUiContext()?.model_import_preview).toBe(SHA)
  })

  it('an expired preview says so in the dialog, with Preview again on the same line', async () => {
    vi.mocked(modelImportApi.readPreview).mockRejectedValue({
      // The backend's own message (for chat) ends "Preview again, then ask."; the dialog line does not repeat its link.
      response: { status: 404, data: { detail: { error_kind: 'import_preview_unknown', message: 'This preview has expired. Preview again, then ask.' } } },
    })
    const { user } = mount()
    await user.click(await screen.findByRole('button', { name: ASK_LABEL }))
    const line = await screen.findByTestId('model-ask-expired')
    expect(line.textContent).toBe(`${ASK_EXPIRED}Preview again`)
    expect(line.textContent).not.toMatch(/404|import_preview/)
    expect(useUIStore.getState().assistantDockOpen).toBe(false)
    expect(useUIStore.getState().modelImportAskSha).toBeNull()
    await user.click(screen.getByRole('button', { name: 'Preview again' }))
    await waitFor(() => expect(modelImportApi.preview).toHaveBeenCalledTimes(2))
  })

  it('a network failure is not called expired', async () => {
    vi.mocked(modelImportApi.readPreview).mockRejectedValue(new Error('Network Error'))
    const { user } = mount()
    await user.click(await screen.findByRole('button', { name: ASK_LABEL }))
    expect((await screen.findByTestId('model-ask-expired')).textContent).toBe(`${ASK_UNCHECKED}Preview again`)
    expect(useUIStore.getState().assistantDockOpen).toBe(false)
  })

  it('the focus trap takes in the dock; Esc closes the one that has focus, dock first', async () => {
    const { user, onClose } = mount()
    await user.click(await screen.findByRole('button', { name: ASK_LABEL }))
    await waitFor(() => expect(useUIStore.getState().modelImportAskSha).toBe(SHA))
    const dockLast = screen.getByRole('button', { name: 'Dock last' })
    dockLast.focus()
    await user.tab()
    const panel = screen.getByTestId('model-import-dialog')
    expect(panel.contains(document.activeElement)).toBe(true)
    await user.tab({ shift: true })
    expect(document.activeElement).toBe(dockLast)
    await user.keyboard('{Escape}')
    expect(useUIStore.getState().assistantDockOpen).toBe(false)
    expect(document.activeElement).toBe(screen.getByTestId('model-ask-btn'))
    expect(screen.queryByTestId('model-discard-confirm')).toBeNull()
    await user.keyboard('{Escape}')
    expect(screen.getByTestId('model-discard-confirm')).toBeTruthy()
    expect(onClose).not.toHaveBeenCalled()
  })

  it('closing the dialog drops the sha, so the dock is no longer raised or told', async () => {
    const { user, view } = mount()
    await user.click(await screen.findByRole('button', { name: ASK_LABEL }))
    await waitFor(() => expect(useUIStore.getState().modelImportAskSha).toBe(SHA))
    view.unmount()
    expect(useUIStore.getState().modelImportAskSha).toBeNull()
    expect(buildUiContext()?.model_import_preview).toBeUndefined()
  })
})
