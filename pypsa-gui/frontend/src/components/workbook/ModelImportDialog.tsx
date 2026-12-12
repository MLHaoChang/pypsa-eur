// Import a model file (PSS/E, PowerFactory, PLEXOS …) as a new project (IMPORT-FLOW-1,
// project-io 04): pick the files, see what they would create and what they could
// not carry, name the project, import, open. The same flow and refusal words as the
// workbook dialog. One host per page opens it from `uiStore.requestModelImport`: the
// wizard's From file tab and the Project Data modal's redirect of a model file.
import { useEffect, useMemo, useRef, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { FileText, Upload } from 'lucide-react'
import toast from 'react-hot-toast'
import { projectsApi } from '../../api/projects'
import { bundlePreview, modelExtensions, modelImportApi, type ModelPreview } from '../../api/modelImport'
import { Dialog } from '../Dialog'
import { Btn } from '../PageKit'
import { useChatReadiness } from '../../hooks/useChatProfiles'
import { useChatStore } from '../../store/chatStore'
import { SkeletonLines } from '../Skeleton'
import { useUIStore } from '../../store/uiStore'
import { useOpenInWorkbench } from '../../hooks/useCreateFromTemplate'
import { useFileImport, type ImportSource } from '../../hooks/useWorkbookImport'
import { AbortAndSwitchButton } from '../../utils/studySwitchToast'
import { numberedCopyName } from '../../utils/nameClashToast'
import { WorkbookReport } from './WorkbookReport'
import { freeName, nameProblem } from './workbookWords'
import { MODEL_HEADINGS, createdToast, willApply } from './modelImportWords'
import { ModelSuggestions } from './ModelSuggestions'

const TITLE = 'Import a model as a new project'
const BTN = 'px-3 py-1.5 text-xs rounded border border-border text-text hover:bg-border/30 disabled:opacity-40'
const LINK = 'shrink-0 text-text underline'
const REFUSAL_ACTION = { 'preview-again': 'Preview again', 'choose-file': 'Choose other files', 'try-again': 'Try again' } as const

// project-io 05 S3: the words of "Ask the assistant about these gaps" (UX U1, U5).
export const ASK_LABEL = 'Ask the assistant about these gaps'
export const ASK_SEED = 'What do the gaps in this import preview mean for my study, and what should I check before I create the project?'
export const ASK_EXPIRED = 'This preview has expired.'
export const ASK_UNCHECKED = 'This preview could not be checked.'
const UNKNOWN_PREVIEW = 'import_preview_unknown'

const isBundle = (files: File[]) => files.length === 1 && /\.pypsaproj\.zip$/i.test(files[0].name)

// A project bundle has its own routes (it keeps results and settings); a model file goes
// through the model-import routes. Both show the same preview and both create a new project.
// `applied` hears how many accepted suggestions the import applied (for the toast).
const makeSource = (applied: (n: number) => void): ImportSource<ModelPreview> => ({
  preview: files => (isBundle(files) ? bundlePreview(files[0]) : modelImportApi.preview(files)),
  create: async (files, sha, name, extra) => {
    if (!isBundle(files)) {
      const made = await modelImportApi.import(files, sha, name, extra?.accepted ?? [])
      applied(made.applied?.length ?? 0)
      return made
    }
    applied(0)
    return { name: (await projectsApi.importBundle(files[0], name)).imported }
  },
  logLine: (files, created) => `Imported '${files.map(f => f.name).join(', ')}' as '${created}'`,
})

export function ModelImportDialog({ initialFiles, onClose }: { initialFiles: File[]; onClose: () => void }) {
  const openInWorkbench = useOpenInWorkbench()
  const appliedCount = useRef(0)
  const source = useMemo(() => makeSource(n => { appliedCount.current = n }), [])
  const done = (name: string) => {
    onClose()
    toast.success(createdToast(name, appliedCount.current))
    openInWorkbench(name)
  }
  const { files, phase, refusal, busy, preview, importAs, open } = useFileImport(source, done)
  const { data: projects = [] } = useQuery({ queryKey: ['projects'], queryFn: projectsApi.list, staleTime: 10_000 })
  const { data: formats } = useQuery({ queryKey: ['model-import-formats'], queryFn: modelImportApi.formats, staleTime: 300_000 })
  const taken = (projects as { name: string }[]).map(p => p.name)
  const accept = useMemo(() => modelExtensions(formats).join(','), [formats])
  const [name, setName] = useState('')
  const [confirmDiscard, setConfirmDiscard] = useState(false)
  const [accepted, setAccepted] = useState<string[]>([])
  // "Preview again" keeps the chosen name; a new pick takes the new model's name.
  const keepName = useRef(false)
  const fileInput = useRef<HTMLInputElement>(null)
  // S3: the assistant, asked about this preview, opens in the dock beside the dialog.
  const chatReady = useChatReadiness().ready === true
  const askSha = useUIStore(s => s.modelImportAskSha)
  const setAskSha = useUIStore(s => s.setModelImportAskSha)
  const dockOpen = useUIStore(s => s.assistantDockOpen)
  const dockWidth = useUIStore(s => s.assistantDockWidth)
  const asking = askSha !== null && dockOpen
  const [askNote, setAskNote] = useState<string | null>(null)
  const askNoteRef = useRef<HTMLParagraphElement>(null)
  // The body scrolls: bring the refusal into view so its "Preview again" is not cut off.
  useEffect(() => { if (askNote) askNoteRef.current?.scrollIntoView?.({ block: 'nearest' }) }, [askNote])
  useEffect(() => () => setAskSha(null), [setAskSha])

  useEffect(() => { if (initialFiles.length) void preview(initialFiles) }, [initialFiles, preview])
  const previewed = phase.step === 'preview' ? phase.preview : null
  const namedFor = useRef<ModelPreview | null>(null)
  useEffect(() => {
    if (!previewed || namedFor.current === previewed) return
    namedFor.current = previewed
    setAskNote(null)
    // A new preview while the assistant is asked: it now reads this one.
    if (useUIStore.getState().modelImportAskSha !== null) setAskSha(isBundle(files) ? null : previewed.sha256)
    // Accepted suggestions that vanished from the new preview are dropped.
    const ids = new Set(previewed.suggestions.filter(s => s.applicable).map(s => s.id))
    setAccepted(a => a.filter(id => ids.has(id)))
    if (keepName.current) { keepName.current = false; return }
    // A model with no name of its own (PLEXOS: "Unnamed Network") is named after its file.
    const stem = previewed.files[0]?.replace(/\.[^.]+$/, '')
    setName(/^unnamed network$/i.test(previewed.suggested_name.trim()) && stem ? stem : previewed.suggested_name)
  }, [previewed, files, setAskSha])

  const shown = phase.step === 'preview' || phase.step === 'importing' ? phase.preview : null
  const requestClose = () => {
    if (busy) return
    if (confirmDiscard) { setConfirmDiscard(false); return }
    if (shown) { setConfirmDiscard(true); return }
    onClose()
  }
  const chooseFiles = () => fileInput.current?.click()
  const pick = (list: FileList | null | undefined) => {
    const fs = Array.from(list ?? [])
    if (fs.length) { setConfirmDiscard(false); void preview(fs) }
  }

  const clashNow = !!refusal?.clash && name.trim() === refusal.clash
  const problem = shown && !clashNow ? nameProblem(name, taken) : null
  const refusalShown = !!refusal && (!refusal.clash || clashNow)
  const refusalChoosesFile = refusalShown && !refusal?.clash && refusal?.action === 'choose-file'
  const useFree = (base: string) => setName(freeName(base, taken, numberedCopyName))
  // Only a preview with rows to cite (gaps, assumptions, suggestions or warnings) offers the ask.
  const hasRows = !!shown && [shown.unmapped, shown.assumed, shown.suggestions, shown.warnings].some(list => list.length > 0)
  const canAsk = chatReady && hasRows && phase.step === 'preview' && !isBundle(files)
  const ask = async () => {
    if (!shown) return
    setAskNote(null)
    try {
      await modelImportApi.readPreview(shown.sha256)
    } catch (err) {
      const res = (err as { response?: { status?: number; data?: { detail?: { error_kind?: string; message?: string } } } })
        .response
      const detail = res?.data?.detail
      // Only the 404 means expired; an unreachable app or another refusal reads as unchecked.
      // The line's own "Preview again" link is the action, so the text does not repeat it.
      setAskNote(detail?.error_kind === UNKNOWN_PREVIEW ? ASK_EXPIRED : ASK_UNCHECKED)
      return
    }
    setAskSha(shown.sha256)
    useUIStore.getState().setAssistantDockOpen(true)
    useChatStore.getState().seedComposer(ASK_SEED)
  }
  const previewAgain = () => { setAskNote(null); keepName.current = true; void preview(files) }
  // Esc in the dock closes the dock (UX U2), and focus returns to the ask button.
  const closeDock = () => { useUIStore.getState().setAssistantDockOpen(false); document.querySelector<HTMLElement>('[data-testid="model-ask-btn"]')?.focus() }
  const dockEl = asking ? document.querySelector<HTMLElement>('[data-testid="assistant-dock"]') : null

  const refusalAction = () => {
    if (!refusal) return
    if (refusal.clash) useFree(refusal.clash)
    else if (refusal.action === 'choose-file') chooseFiles()
    else if (refusal.action === 'preview-again' && files.length) { keepName.current = true; void preview(files) }
    else if (shown) void importAs(name, { accepted })
    else if (files.length) void preview(files)
  }

  return (
    <Dialog open onClose={requestClose} title={TITLE} z={10000} dismissOnBackdrop={false} data-no-panel-close
      data-testid="model-import-dialog"
      // While the assistant is asked, the backdrop stops at the dock, which sits above it.
      {...(asking ? { className: 'fixed inset-y-0 left-0 flex items-center justify-center', style: { right: dockWidth } } : {})}
      alsoTrap={asking ? { element: dockEl, onEscape: closeDock } : null}
      panelClassName="bg-bg rounded-lg shadow-2xl w-[40rem] max-w-[94vw] max-h-[85vh] flex flex-col overflow-hidden border border-border">
      <input ref={fileInput} type="file" multiple accept={accept} className="hidden" data-testid="model-file-input"
        onChange={e => { pick(e.target.files); e.target.value = '' }} />
      <div className="px-4 py-3 border-b border-border">
        <div className="text-sm font-semibold text-text">{TITLE}</div>
        <div className="text-[11px] text-muted">
          The files are read and checked first: nothing is created until you choose Create project, and the project open now is not changed.
        </div>
      </div>
      <div className="flex-1 overflow-auto px-4 py-3 text-xs flex flex-col gap-3">
        {files.length > 0 ? (
          <p className="flex items-center gap-2 text-text" data-testid="model-files">
            <FileText size={13} className="text-accent shrink-0" />
            <span className="truncate">{files.map(f => f.name).join(', ')}</span>
            {!busy && phase.step !== 'not-opened' && !refusalChoosesFile && (
              <button type="button" className={`${LINK} ml-auto`} onClick={chooseFiles}>Choose other files</button>
            )}
          </p>
        ) : (
          <button type="button" data-testid="model-drop" onClick={chooseFiles}
            onDragOver={e => e.preventDefault()}
            onDrop={e => { e.preventDefault(); pick(e.dataTransfer.files) }}
            className="flex flex-col items-center gap-1.5 px-6 py-8 border-2 border-dashed border-border rounded-lg hover:border-accent/40">
            <Upload size={22} className="text-muted" />
            <span className="text-sm font-medium text-text">Choose a model file{formats?.length ? ` (${modelExtensions(formats).join(' ')})` : ''}</span>
            <span className="text-[11px] text-muted">or drop it here. A model in several files: choose them together.</span>
          </button>
        )}

        {refusal && refusalShown && (
          <p className="flex items-baseline gap-2 text-danger" role="alert" data-testid="model-refusal">
            <span>{refusal.message}</span>
            <button type="button" className={LINK} data-testid="model-refusal-action" onClick={refusalAction} disabled={busy}>
              {refusal.clash ? `Use “${freeName(refusal.clash, taken, numberedCopyName)}”` : REFUSAL_ACTION[refusal.action]}
            </button>
          </p>
        )}

        {phase.step === 'previewing' && <SkeletonLines what="the model preview" rows={5} testId="model-previewing" />}

        {shown && (
          <>
            <p className="text-muted" data-testid="model-format">Read as {shown.format_label}.</p>
            <label className="flex flex-col gap-1">
              <span className="text-muted">Project name</span>
              <input value={name} onChange={e => setName(e.target.value)} aria-label="Project name" data-testid="model-name"
                disabled={phase.step === 'importing'}
                className="px-2.5 py-1.5 text-xs border border-border rounded bg-bg text-text focus:outline-none focus:border-accent" />
            </label>
            <WorkbookReport headings={MODEL_HEADINGS} testId="model-report" hideSuggestions
              contents={{ report: { ...shown, source_format: shown.format_label, source_files: shown.files } }} />
            <ModelSuggestions title={MODEL_HEADINGS.suggestions} suggestions={shown.suggestions}
              accepted={accepted} onChange={setAccepted} disabled={phase.step === 'importing'} />
            {canAsk && (
              <div className="flex flex-col items-start gap-1.5" data-testid="model-ask">
                <Btn type="button" data-testid="model-ask-btn" onClick={() => { void ask() }}>
                  {ASK_LABEL}
                </Btn>
                {askNote && (
                  <p ref={askNoteRef} className="flex items-baseline gap-2 text-danger" role="alert" data-testid="model-ask-expired">
                    <span>{askNote}</span>
                    <button type="button" className={LINK} onClick={previewAgain} disabled={busy}>Preview again</button>
                  </p>
                )}
              </div>
            )}
          </>
        )}

        {phase.step === 'opening' && <p role="status" className="text-muted" data-testid="model-opening">Opening ‘{phase.name}’…</p>}
        {phase.step === 'not-opened' && (
          <p role="status" className="flex items-baseline gap-2 text-warn" data-testid="model-not-opened">
            <span>Created ‘{phase.name}’, not opened: {phase.reason}</span>
            <button type="button" className={LINK} data-testid="model-try-open" onClick={() => { void open(phase.name) }}>Try again</button>
            {phase.study && <AbortAndSwitchButton retry={() => open(phase.name)} label={phase.study} className={LINK} />}
          </p>
        )}
      </div>
      <div className="px-4 py-3 border-t border-border flex items-center justify-end gap-2">
        {confirmDiscard ? (<>
          <span className="mr-auto text-[11px] text-text" data-testid="model-discard-confirm">
            Close and discard this preview? Nothing has been created.
          </span>
          <button type="button" className={BTN} onClick={() => setConfirmDiscard(false)}>Keep</button>
          <button type="button" className="px-3 py-1.5 text-xs rounded bg-accent text-on-accent hover:opacity-90" onClick={onClose}>Discard</button>
        </>) : phase.step === 'not-opened' ? (
          <button type="button" className={BTN} onClick={onClose}>Close</button>
        ) : (<>
          {problem && (
            <span className="mr-auto flex items-baseline gap-2 text-[11px] text-muted" data-testid="model-import-why">
              <span>{problem}</span>
              {name.trim() && (
                <button type="button" className={LINK} data-testid="model-use-free-name" onClick={() => useFree(name)}>
                  Use “{freeName(name, taken, numberedCopyName)}”
                </button>
              )}
            </span>
          )}
          {shown?.suggestions.some(s => s.applicable) && (
            <span className="text-[11px] text-muted" data-testid="model-suggestions-summary">{willApply(accepted.length)}</span>
          )}
          <button type="button" className={BTN} onClick={requestClose} disabled={busy}>Cancel</button>
          {shown && (
            <button type="button" data-testid="model-import-btn"
              disabled={busy || problem !== null || clashNow}
              onClick={() => { void importAs(name, { accepted }) }}
              className="px-3 py-1.5 text-xs rounded bg-accent text-on-accent hover:opacity-90 disabled:opacity-40">
              {phase.step === 'importing' ? 'Creating…' : 'Create project'}
            </button>
          )}
        </>)}
      </div>
    </Dialog>
  )
}

/** The page's one model-import dialog, opened by `requestModelImport`. */
export function ModelImportHost() {
  const request = useUIStore(s => s.modelImportRequest)
  const clear = useUIStore(s => s.clearModelImportRequest)
  if (!request) return null
  return <ModelImportDialog key={request.id} initialFiles={request.files} onClose={clear} />
}
