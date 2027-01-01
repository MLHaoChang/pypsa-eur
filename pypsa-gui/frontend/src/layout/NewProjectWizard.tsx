import { Fragment, useState, useRef, useEffect, useCallback, useId } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  FolderInput,
  FilePlus, FolderOpen, BookOpen, Upload, Copy as CopyIcon, X, AlertTriangle,
  Sparkles, FlaskConical, Scale,
} from 'lucide-react'
import toast from 'react-hot-toast'
import type { ProjectInfo } from '../api/types'
import { projectsApi } from '../api/projects'
import { formatApiDetail } from '../api/client'
import { useAuthMode } from '../auth/AuthModeProvider'
import { useCreateFromTemplate, useOpenInWorkbench, useOptionalNavigate } from '../hooks/useCreateFromTemplate'
import { useHubDesignStore } from '../pages/hubDesign/hubDesignStore'
import { DcLoadForm } from '../pages/hubDesign/cards/DcLoadForm'
import { GenericSiteForm, OWN_SITE_TILE } from '../pages/hubDesign/cards/GenericSiteForm'
import { DC_TEMPLATES } from '../pages/hubDesign/dcLoadForm'
import FromFolderTab from './FromFolderTab'
import { ioApi } from '../api/io'
import { hasModelExtension, modelExtensions, modelImportApi } from '../api/modelImport'
import { networkApi } from '../api/network'
import { useUIStore } from '../store/uiStore'
import { invalidateNetworkQueries, formatRelativeTime } from '../utils/projectActions'
import { nk } from '../utils/queryKeys'
import { DETAILS_UNREADABLE, detailsText } from '../utils/projectDetails'
import { showImportNotes } from '../utils/importNotes'
import { appLog } from '../store/simulationStore'
import { Dialog } from '../components/Dialog'
import { gridspineApi } from '../api/gridspine'
import { GUIDED_QUESTIONS, useDecisionEntry, type GuidedQuestion } from '../pages/decision/useDecisionEntry'
import { useLocalSettings } from '../hooks/useLocalSettings'
import { CREATE_LABEL } from './newProjectVocabulary'

// NewProjectWizard — replaces the single-input NewProjectModal with a 4-tab
// flow per the design spec. Tabs:
//
//   • Blank       — name + create empty project (legacy behaviour)
//   • Template    — pick a curated example network
//   • Import file — drop a .pypsaproj.zip (full project + results); .nc wraps as project
//   • Clone       — fork an existing project under a new name
//
// Tabs share a single header + the same `onClose`. Submission paths vary per
// tab: Blank calls the legacy `onConfirm(name)` to mirror the existing
// create-empty path; the other three drive their own mutations directly so
// the wizard can manage its own loading/error UX.

export interface NewProjectWizardProps {
  existingProjects: ProjectInfo[]
  // "Create blank". `overwrite` is true only when the overwrite warning was shown.
  onConfirm: (name: string, overwrite: boolean) => void
  onClose: () => void
  isPending: boolean
  // Which tab to land on. The projects home surfaces the four tabs as four
  // separate action cards, so it needs to open the wizard already on the one
  // the user clicked; the workbench omits it and gets 'blank'.
  initialTab?: NewProjectTab
  // The Duplicate tab starts with this project picked (the card menu's Duplicate).
  initialCloneSource?: string
  /** A project card opens only the copy flow with this exact source selected. */
  fixedCloneProject?: Pick<ProjectInfo, 'id' | 'name' | 'owner_email'>
  // Called after a decision study's intake was opened (the `decision` tab).
  // The projects home passes a navigation into the workbench, where the
  // decision panel lives; the workbench omits it.
  onDecisionStart?: () => void
}

export type NewProjectTab = 'blank' | 'template' | 'file' | 'clone' | 'folder' | 'study' | 'decision'
type Tab = NewProjectTab

// Curated example networks. `available: true` templates are backed by a real
// network.nc under backend/project_templates/<id> and import via
// projectsApi.createFromTemplate. See project_templates/_build.py for how each
// is generated (3bus/ieee14 are synthetic; belgium is PyPSA-Eur's own test
// network — the OSM-derived Belgian grid clustered to 5 nodes).
// Exported for the hub-design Start card (guided-mode spec §5.3), which offers
// the energy-hub rows of this same table.
export const TEMPLATES = [
  { id: '3bus',    name: '3-Bus Tutorial', description: 'Minimal AC network — 3 buses, 3 lines, 1 generator. Best starting point for learning PyPSA.', buses: 3,  lines: 3,  badge: 'simple',    available: true },
  { id: 'ieee14',  name: 'IEEE 14-Bus',    description: 'Classic test case. 14 buses, 17 lines, 3 transformers, 5 generators. Stable baseline for benchmarking.',     buses: 14, lines: 17, badge: 'reference', available: true },
  { id: 'belgium', name: 'Belgium Grid',   description: "PyPSA-Eur's Belgian network — OSM-derived HV grid clustered to 5 regions, with wind, solar, nuclear, gas, batteries and H2. Solves out of the box.", buses: 10, lines: 6, badge: 'PyPSA-Eur', available: true },
  // Built by gridspine's own producer (project_templates/_build.py::build_ieee39),
  // so a project made from it, solved and saved, is a valid dispatch source for
  // a planning → dynamics study — its generators are the detailed grid's units.
  { id: 'ieee39',  name: 'IEEE 39-Bus (New England)', description: 'The New England test system Planning → dynamics uses — 39 buses, 10 synchronous units (9 committable), 5 wind and solar sites, 24 h. Solve and save it, then pick it as a study\'s dispatch source.', buses: 39, lines: 35, badge: 'planning → dynamics', available: true },
  // P19 Energy Hub templates (project_templates/eh_templates.py): tagged,
  // with outage data, a stress-scenario registry, VOLL and a recommended
  // archetype pack — open the Energy Hub panel and press Run.
  { id: 'eh_datacenter', name: 'Data Center Energy Hub', description: '50 MW hyperscale campus behind a weak 40 MW grid connection: critical IT with UPS, gas gensets, rooftop PV, expansion candidates. Ready for an Energy Hub study on a weak grid connection.', buses: 3, lines: 0, badge: 'energy hub', available: true },
  { id: 'eh_h2_hub', name: 'Industrial Hydrogen Hub', description: 'Grid-connected site with wind, PV, electrolyser, H2 storage and fuel cell, critical process load and H2 offtake. Ready for an Energy Hub study on a strong grid.', buses: 3, lines: 0, badge: 'energy hub', available: true },
  { id: 'eh_microgrid', name: 'Island Microgrid', description: 'Island system that must run without its subsea tie: PV, wind, battery, diesel fleet, critical hospital feeder. Ready for an off-grid Energy Hub study.', buses: 3, lines: 0, badge: 'energy hub', available: true },
  // E2E demo plan 2026-10-14, slice 8: the same campus planned from a projected load over three periods.
  { id: 'eh_datacenter_staged', name: 'Data Center Energy Hub (staged growth)', description: 'The data center planned from a projected load: IT grows 12 → 24 → 36 MW over 2027, 2030 and 2035 while the utility energizes a 55 MW connection in steps (15 MW until 2030). Genset and battery candidates per period. Multi-period; ready for an Energy Hub study on a connection limited until it is fully energized.', buses: 3, lines: 0, badge: 'energy hub', available: true },
  // Generic-site E2E H1/M1: the hydrogen hub and the island planned over three periods.
  { id: 'eh_h2_hub_staged', name: 'Industrial Hydrogen Hub (staged growth)', description: 'The hydrogen hub planned from a growing H2 demand: the offtake grows 10 → 18 → 25 MW over 2027, 2030 and 2035 on a 200 MW connection. Wind, solar, battery and electrolyser candidates per period. Multi-period; ready for an Energy Hub study on a strong grid.', buses: 3, lines: 0, badge: 'energy hub', available: true },
  { id: 'eh_ammonia_staged', name: 'Green Ammonia Hub (staged growth)', description: 'The hydrogen hub making green ammonia for a contracted delivery of 50 → 100 → 150 t/d over 2027, 2030 and 2035 on a 200 MW connection. A fixed 160 t/d Haber-Bosch loop with a minimum load and restart time, H2 and NH3 tanks to size, and wind, solar, battery and electrolyser candidates per period. Shortfall is bought in as grey ammonia or paid as a penalty. Multi-period; ready for an Energy Hub study on a strong grid.', buses: 4, lines: 0, badge: 'energy hub', available: true },
  { id: 'eh_concentrator_staged', name: 'Mining Concentrator (staged growth)', description: 'A copper concentrator on a weak, staged grid connection: the mine feeds 800 → 1000 → 1200 t/h of ore over 2027, 2030 and 2035 through a crusher, a coarse-ore stockpile, 2 (then 3) mill lines and flotation to a concentrate shed that loads a vessel every 21 days. The 2027 connection is non-firm (25 MW, curtailed to 15 MW in 300 h), firm from 2030; PV, BESS and stockpile-extension candidates per period. Planned on an hourly window of 1,030 h per period, weighted to the full year, so the shed\'s stock carries across shipments.', buses: 6, lines: 0, badge: 'energy hub', available: true },
  { id: 'eh_ipp_hybrid', name: 'Renewables IPP with battery', description: 'A 60 MW wind farm and a 50 MWp PV plant with an optional battery behind one 70 MW grid connection, over a full hourly 2030 on an illustrative day-ahead price. Size the battery and weigh PPA against merchant revenue; financial PPAs and a 25-year investment case. Generation-only.', buses: 2, lines: 0, badge: 'energy hub', available: true },
  { id: 'eh_microgrid_staged', name: 'Island Microgrid (staged growth)', description: 'The island microgrid planned from a growing load: residential demand up 40 % and the hospital up 20 % by 2035. Diesel, battery, PV and wind candidates per period. Multi-period; ready for an off-grid Energy Hub study.', buses: 3, lines: 0, badge: 'energy hub', available: true },
] as const

export default function NewProjectWizard({
  existingProjects, onConfirm, onClose, isPending, initialTab = 'blank', initialCloneSource, fixedCloneProject, onDecisionStart,
}: NewProjectWizardProps) {
  const [tab, setTab] = useState<Tab>(fixedCloneProject ? 'clone' : initialTab)
  const title = fixedCloneProject ? 'Copy project' : 'New project'
  const { authEnabled } = useAuthMode()
  const titleId = useId()

  return (
    <Dialog
      open
      onClose={onClose}
      aria-labelledby={titleId}
      panelClassName="bg-bg rounded-xl shadow-2xl w-[640px] max-w-[95vw] max-h-[88vh] overflow-hidden flex flex-col"
    >
      {/* Header. Carries the wizard's testid because Dialog renders the panel
          itself and takes no testid — the header is the wizard's first own
          element, so its presence and the wizard's are the same fact. */}
      <div
        className="flex items-center justify-between px-4 py-3 border-b border-border shrink-0"
        data-testid="new-project-wizard"
      >
        <div className="flex items-center gap-2">
          <FilePlus size={15} className="text-accent" />
          <span id={titleId} className="text-sm font-semibold text-text">{title}</span>
        </div>
        <button onClick={onClose} aria-label={fixedCloneProject ? 'Close copy project dialog' : 'Close new project dialog'} className="p-1 text-muted hover:text-text transition-colors">
          <X size={15} />
        </button>
      </div>

      {/* Tab strip */}
      {!fixedCloneProject && <div className="flex items-center border-b border-border shrink-0 px-2">
        <TabBtn id="blank"    active={tab === 'blank'}    onClick={() => setTab('blank')}    icon={<FilePlus size={12} />}   label={CREATE_LABEL.blank} />
        <TabBtn id="template" active={tab === 'template'} onClick={() => setTab('template')} icon={<BookOpen size={12} />}    label={CREATE_LABEL.template} />
        <TabBtn id="file"     active={tab === 'file'}     onClick={() => setTab('file')}     icon={<Upload size={12} />}     label={CREATE_LABEL.file} />
        <TabBtn id="clone"    active={tab === 'clone'}    onClick={() => setTab('clone')}    icon={<CopyIcon size={12} />}   label={CREATE_LABEL.clone} />
        <TabBtn id="study"    active={tab === 'study'}    onClick={() => setTab('study')}    icon={<FlaskConical size={12} />} label={CREATE_LABEL.study} />
        <TabBtn id="decision" active={tab === 'decision'} onClick={() => setTab('decision')} icon={<Scale size={12} />}        label={CREATE_LABEL.decision} />
        {/* DESKTOP ONLY. The route it calls takes a server-side path, so it
            404s when auth is on — offering the tab there would be a dead end
            of exactly the kind the "Open admin" button turned out to be. */}
        {!authEnabled && (
          <TabBtn id="folder" active={tab === 'folder'} onClick={() => setTab('folder')} icon={<FolderInput size={12} />} label={CREATE_LABEL.folder} />
        )}
      </div>}

      {/* Body */}
      <div className="flex-1 min-h-0 overflow-y-auto">
        {tab === 'blank'    && <BlankTab    existingProjects={existingProjects} onConfirm={onConfirm} onClose={onClose} isPending={isPending} />}
        {tab === 'template' && <TemplateTab onClose={onClose} />}
        {tab === 'file'     && <FromFileTab onClose={onClose} />}
        {tab === 'clone'    && <CloneTab    existingProjects={existingProjects} onClose={onClose} initialSource={initialCloneSource} fixedSource={fixedCloneProject} />}
        {tab === 'study'    && <StudyTab    existingProjects={existingProjects} onClose={onClose} />}
        {tab === 'decision' && <DecisionTab existingProjects={existingProjects} onClose={onClose} onStarted={onDecisionStart} onBlank={() => setTab('blank')} />}
        {tab === 'folder' && !authEnabled && <FromFolderTab onClose={onClose} />}
      </div>
    </Dialog>
  )
}

function TabBtn({ active, onClick, icon, label }: {
  id: Tab
  active: boolean
  onClick: () => void
  icon: React.ReactNode
  label: string
}) {
  return (
    <button
      onClick={onClick}
      className={`px-3 py-2 text-[12px] flex items-center gap-1.5 border-b-2 -mb-px transition-colors
        ${active ? 'border-accent text-accent font-medium' : 'border-transparent text-muted hover:text-text'}`}
    >
      {icon}
      {label}
    </button>
  )
}

/** Ends "A project named X already exists": what an overwrite would replace. */
function existingHolds(project: ProjectInfo): string {
  return project.details_unreadable
    ? `. ${DETAILS_UNREADABLE}, so it may hold data.`
    : ` with ${project.bus_count} buses.`
}

// ── Tab 1: Blank — direct port of the legacy NewProjectModal body ─────────

function BlankTab({ existingProjects, onConfirm, onClose, isPending }: NewProjectWizardProps) {
  const [name, setName] = useState('new_project')
  const inputRef = useRef<HTMLInputElement>(null)
  // Dialog's own initial-focus effect now guards against stealing focus
  // already claimed inside the panel (see Dialog.tsx), so this plain
  // synchronous focus+select is enough — no microtask deferral needed.
  useEffect(() => { inputRef.current?.focus(); inputRef.current?.select() }, [])

  const trimmed = name.trim()
  const existing = existingProjects.find(p => p.name === trimmed)
  // Whatever its bus count: an empty project can still hold a chat history.
  const willOverwrite = existing !== undefined
  const commit = () => { if (trimmed) onConfirm(trimmed, willOverwrite) }
  // P30 (B6): the backend's own projects root (local mode). Hosted mode
  // (404 → null) and a failed read show no line rather than a wrong path.
  // The folder itself is never named (gate B6-1): the backend's allocator
  // may change it (`Grid` beside `grid` → `Grid (2)`, `Study.` → `Study`,
  // `CON` → `CON_`), so only the root is a true statement.
  const { data: localSettings } = useLocalSettings()
  const root = localSettings?.projects_root?.replace(/[\\/]+$/, '') || null
  const sep = root && root.includes('\\') && !root.includes('/') ? '\\' : '/'

  const handleBrowse = async () => {
    // eslint-disable-next-line @typescript-eslint/no-explicit-any
    const w = window as any
    if (typeof w.showDirectoryPicker !== 'function') {
      toast.error('Folder picker requires a Chromium-based browser. Type the project name instead.')
      return
    }
    try {
      const handle = await w.showDirectoryPicker({ mode: 'read' })
      if (handle?.name) {
        setName(handle.name)
        setTimeout(() => inputRef.current?.select(), 0)
      }
    } catch (e) {
      if ((e as { name?: string })?.name !== 'AbortError') {
        toast.error(`Could not pick folder: ${(e as Error)?.message ?? e}`)
      }
    }
  }

  return (
    <div className="p-5 space-y-4">
      <label className="flex flex-col gap-1.5">
        <span className="text-xs font-medium text-text">Project name</span>
        <div className="flex items-stretch gap-1.5">
          <input
            ref={inputRef}
            type="text"
            value={name}
            onChange={e => setName(e.target.value)}
            onKeyDown={e => { if (e.key === 'Enter') commit() }}
            className="flex-1 px-2.5 py-1.5 text-sm border border-border rounded focus:outline-none focus:border-accent focus:ring-1 focus:ring-accent/20 font-mono"
            placeholder="my_project"
          />
          <button
            type="button"
            onClick={handleBrowse}
            title="Pick a folder — its name will be used as the project name"
            className="flex items-center gap-1 px-2.5 py-1.5 text-xs border border-border rounded hover:border-accent hover:text-accent transition-colors text-muted"
          >
            <FolderOpen size={13} /> Browse…
          </button>
        </div>
        {root && (
          <span className="text-[10px] text-muted" data-testid="new-project-saved-to">
            Saved in a folder named after the project, under <span className="font-mono">{root}{sep}</span>
          </span>
        )}
      </label>

      {willOverwrite && (
        <div className="flex items-start gap-2 px-3 py-2 bg-warn/10 border border-warn/30 rounded text-xs text-warn">
          <AlertTriangle size={13} className="shrink-0 mt-0.5" />
          <span>
            A project named <strong>{trimmed}</strong> already exists{existingHolds(existing)}
            Creating a new project here will <strong>overwrite it</strong>, including its chat history.
          </span>
        </div>
      )}

      <p className="text-[11px] text-muted leading-relaxed">
        Creates a blank project — the canvas starts empty. Add components from the sidebar palette
        or switch to the <strong>{CREATE_LABEL.file}</strong> tab to import an existing network.
      </p>

      <div className="flex gap-2 pt-2 border-t border-border justify-end -mx-5 px-5">
        <button
          onClick={onClose}
          className="px-3 py-1.5 border border-border rounded text-xs text-muted hover:text-text transition-colors"
        >
          Cancel
        </button>
        <button
          onClick={commit}
          disabled={!trimmed || isPending}
          className={`px-4 py-1.5 rounded text-xs font-semibold transition-colors disabled:opacity-40
            ${willOverwrite
              ? 'bg-warn text-on-status hover:bg-warn/90'
              : 'bg-accent text-on-accent hover:bg-accent/90'}`}
        >
          {isPending ? 'Creating…' : willOverwrite ? 'Overwrite & Create' : 'Create blank project'}
        </button>
      </div>
    </div>
  )
}

// ── Tab 2: Template — curated example networks ────────────────────────────

// Obstacle 2 (guided-mode spec §2.6): a project created here must open the
// workbench — `useOpenInWorkbench` (hooks/useCreateFromTemplate.ts, lifted
// there in P24 together with the Templates tab's mutation).

function TemplateTab({ onClose }: { onClose: () => void }) {
  // The create mutation is shared with the hub-design Start card (P24):
  // G4 note, current project, close, then open in the workbench.
  const importMut = useCreateFromTemplate({ onCreated: () => onClose() })

  const handlePick = useCallback((id: string, available: boolean) => {
    if (!available) {
      toast(`This template isn't bundled yet. Use the ${CREATE_LABEL.file} tab to import a .nc network instead.`, {
        icon: '📂',
        duration: 5000,
      })
      return
    }
    // A data center opens its setup form under the tile instead (DC 22).
    if (DC_TEMPLATES.includes(id)) { setDcForm(f => (f === id ? null : id)); return }
    importMut.mutate(id)
  }, [importMut])
  const [dcForm, setDcForm] = useState<string | null>(null)

  // Which card (if any) is mid-import — used to show a per-card spinner label.
  const pendingId = importMut.isPending ? importMut.variables : null

  // The generic site is set up in a form, not created on click: the form opens
  // under its tile here, as a data centre's does, so creating it never leaves
  // the mode the user is in (te 20, TE2E-20-EDIT-1).
  const [siteForm, setSiteForm] = useState(false)

  return (
    <div className="p-5">
      <div className="flex items-start gap-2 mb-3 px-2.5 py-2 bg-bg/60 border border-border/60 rounded text-[11px] text-muted">
        <Sparkles size={11} className="text-accent shrink-0 mt-0.5" />
        <span>
          Pre-built example networks. Click one to create a new editable project —
          the network is copied in and loaded immediately. Templates marked
          <strong> soon</strong> aren't bundled yet.
        </span>
      </div>
      <div className="grid grid-cols-2 gap-3">
        {TEMPLATES.map(t => {
          const loading = pendingId === t.id
          const disabled = importMut.isPending || !t.available
          return (
            <Fragment key={t.id}>
            <button
              onClick={() => handlePick(t.id, t.available)}
              aria-expanded={DC_TEMPLATES.includes(t.id) ? dcForm === t.id : undefined}
              disabled={disabled}
              title={t.available
                ? `Create a new project from the ${t.name} template`
                : `Not bundled yet — use the ${CREATE_LABEL.file} tab instead`}
              className={`text-left border rounded-lg p-3.5 flex flex-col gap-2 transition-all
                ${t.available
                  ? 'border-border hover:border-accent/60 hover:bg-accent/5 cursor-pointer'
                  : 'border-dashed border-border/60 opacity-60 hover:opacity-90 cursor-not-allowed'}
                ${importMut.isPending && !loading ? 'opacity-40' : ''}`}
            >
              <div className="flex items-baseline gap-2">
                <span className="text-sm font-semibold text-text">{t.name}</span>
                {!t.available && (
                  <span className="text-[9px] uppercase tracking-wide bg-muted/15 text-muted px-1.5 py-px rounded">
                    soon
                  </span>
                )}
                {loading && (
                  <span className="text-[9px] uppercase tracking-wide bg-accent/15 text-eyebrow px-1.5 py-px rounded animate-pulse">
                    creating…
                  </span>
                )}
              </div>
              <div className="text-[11px] text-muted leading-relaxed flex-1">{t.description}</div>
              <div className="text-[10px] text-muted font-mono">{t.buses} buses · {t.lines} lines · {t.badge}</div>
            </button>
            {dcForm === t.id && (
              <div className="col-span-2">
                <DcLoadForm templateId={t.id} templateName={t.name} create={importMut}
                  onCancel={() => setDcForm(null)} disabledReason={null} />
              </div>
            )}
            </Fragment>
          )
        })}
        <button
          type="button"
          data-testid="wizard-template-own-site"
          onClick={() => setSiteForm(o => !o)}
          aria-expanded={siteForm}
          disabled={importMut.isPending}
          title={`${OWN_SITE_TILE}: choose its type, load and grid connection`}
          className="text-left border rounded-lg p-3.5 flex flex-col gap-2 transition-all border-border hover:border-accent/60 hover:bg-accent/5 cursor-pointer"
        >
          <span className="text-sm font-semibold text-text">{OWN_SITE_TILE}</span>
          <div className="text-[11px] text-muted leading-relaxed flex-1">
            A factory, hospital, office building or campus that is not a data center: choose its type,
            set its load and grid connection, and plan what to build.
          </div>
          <div className="text-[10px] text-muted font-mono">generic site · energy hub</div>
        </button>
        {siteForm && (
          <div className="col-span-2" data-testid="wizard-site-form">
            <GenericSiteForm create={importMut} onCancel={() => setSiteForm(false)} disabledReason={null} />
          </div>
        )}
      </div>
    </div>
  )
}

// ── Tab 3: From file — prefer .pypsaproj.zip (full project + results) ─────

function _uniqueProjectName(base: string, existing: string[]): string {
  const taken = new Set(existing.map(n => n.toLowerCase()))
  let name = base.trim() || 'imported_project'
  if (!taken.has(name.toLowerCase())) return name
  let i = 2
  while (taken.has(`${name}_${i}`.toLowerCase())) i += 1
  return `${name}_${i}`
}

function FromFileTab({ onClose }: { onClose: () => void }) {
  const qc = useQueryClient()
  const setCurrentProject = useUIStore(s => s.setCurrentProject)
  const setProjectName    = useUIStore(s => s.setProjectName)
  const openInWorkbench = useOpenInWorkbench()
  const [dragOver, setDragOver] = useState(false)
  const { data: existingProjects = [] } = useQuery({
    queryKey: ['projects'],
    queryFn: projectsApi.list,
    staleTime: 10_000,
  })

  const { data: formats } = useQuery({
    queryKey: ['model-import-formats'],
    queryFn: modelImportApi.formats,
    staleTime: 300_000,
    retry: false,
  })
  const modelExts = modelExtensions(formats)

  const importMut = useMutation({
    mutationFn: async (file: File) => {
      const lower = file.name.toLowerCase()
      // Raw PyPSA netcdf or MATPOWER case: load into memory, then Save as a new project.
      // Network-only (no results_state.pkl / solver sidecars).
      if (lower.endsWith('.nc') || lower.endsWith('.m')) {
        const summary = lower.endsWith('.nc') ? await ioApi.importNetcdf(file) : await ioApi.importMatpower(file)
        const base = file.name.replace(/\.(nc|m)$/i, '').trim() || 'imported_project'
        const names = (existingProjects as { name: string }[]).map(p => p.name)
        const name = _uniqueProjectName(base, names)
        await projectsApi.save(name, false, true, undefined, true)
        return { imported: name, summary }
      }
      throw new Error(
        `Unsupported file. Use a .pypsaproj.zip project file, a .nc or .m network file, an .xlsx input workbook or a model file (${modelExts.join(' ') || 'PSS/E, PowerFactory, PLEXOS'}).`,
      )
    },
    onSuccess: (res) => {
      // G4 (guided-mode spec §3.4): a new project starts Guided unless the
      // user chose a mode explicitly. First, before any navigation.
      useUIStore.getState().noteNewProjectCreated('file')
      invalidateNetworkQueries(qc, res.imported)
      qc.invalidateQueries({ queryKey: nk(res.imported, 'results') })
      qc.invalidateQueries({ queryKey: ['projects'] })
      setCurrentProject(res.imported)
      setProjectName(res.imported)
      appLog('INFO', `Imported '${res.imported}' via wizard (${res.summary.buses} buses)`)
      toast.success(`Opened project “${res.imported}”`)
      showImportNotes(res.summary)
      onClose()
      openInWorkbench(res.imported)
    },
    onError: (e: Error) => toast.error(`Import failed: ${e.message}`),
  })

  const onFiles = (list: File[]) => {
    const file = list[0]
    if (!file) return
    // A project file or a model file is previewed before anything is created (IMPORT-FLOW-1):
    // the model dialog takes the files from here. A model can be several files (a PSS/E
    // case and its dynamics), so a choice of several files goes there as a set.
    if (/\.pypsaproj\.zip$/i.test(file.name) || list.length > 1 || hasModelExtension(file.name, modelExts) && !/\.xlsx$/i.test(file.name)) {
      onClose()
      useUIStore.getState().requestModelImport(list)
      return
    }
    // An Excel input workbook is previewed before anything is created (IMPORT-FLOW-1):
    // the workbook dialog takes the file from here.
    if (file.name.toLowerCase().endsWith('.xlsx')) {
      onClose()
      useUIStore.getState().requestWorkbookImport(file)
      return
    }
    importMut.mutate(file)
  }

  return (
    <div className="p-5">
      <label
        className={`flex flex-col items-center justify-center gap-2 px-6 py-12 border-2 border-dashed rounded-lg cursor-pointer transition-colors
          ${dragOver ? 'border-accent bg-accent/5' : 'border-border hover:border-accent/40 hover:bg-bg/40'}`}
        onDragOver={e => { e.preventDefault(); setDragOver(true) }}
        onDragLeave={() => setDragOver(false)}
        onDrop={e => {
          e.preventDefault()
          setDragOver(false)
          onFiles(Array.from(e.dataTransfer.files ?? []))
        }}
      >
        <Upload size={28} className="text-muted" />
        <span className="text-sm font-medium text-text">Drop a .pypsaproj.zip project file or a model file here</span>
        <span className="text-[11px] text-muted">or click to browse · a model in several files: choose them together</span>
        <input
          type="file"
          multiple
          accept={['.pypsaproj.zip', '.nc', '.m', '.xlsx', ...modelExts].join(',')}
          className="hidden"
          onChange={e => {
            onFiles(Array.from(e.target.files ?? []))
            e.target.value = ''
          }}
        />
      </label>
      {importMut.isPending && (
        <div className="mt-3 text-xs text-muted text-center animate-pulse">
          Importing… (can take 30 s+ for large time-series bundles)
        </div>
      )}
      <p className="text-[11px] text-muted leading-relaxed mt-4">
        <strong>.pypsaproj.zip</strong> — recommended. Full project: network + solve results + solver config + layout.
        Restores Results tabs when the file was saved after a solve.
        <br />
        <strong>.nc</strong> — PyPSA network only; wrapped as a new project (no GUI side-results).
        <br />
        <strong>.m</strong> — MATPOWER case; wrapped as a new project like .nc.
        <br />
        <strong>.xlsx</strong>: an Excel input workbook you filled in. It shows what it reads before the project is created.
        {(formats ?? []).filter(f => f.id !== 'excel').map(f => (
          <Fragment key={f.id}>
            <br />
            <strong>{f.extensions.join(' ')}</strong>: {f.label}. It shows what it carries and what it does not before the project is created.
          </Fragment>
        ))}
      </p>
    </div>
  )
}

// ── Tab 4: Clone — fork an existing project ───────────────────────────────

function hasUnsaved(info: { depth: number; unsaved: boolean } | undefined): boolean {
  return !!info && (info.unsaved || info.depth > 0)
}

function CloneTab({ existingProjects, onClose, initialSource, fixedSource }: {
  existingProjects: ProjectInfo[]
  onClose: () => void
  initialSource?: string
  fixedSource?: NewProjectWizardProps['fixedCloneProject']
}) {
  const qc = useQueryClient()
  const setCurrentProject = useUIStore(s => s.setCurrentProject)
  const setProjectName    = useUIStore(s => s.setProjectName)
  const currentProject    = useUIStore(s => s.currentProject)
  const lastProjectId     = useUIStore(s => s.lastProjectId)
  const readOnly          = useUIStore(s => s.readOnly)
  const openInWorkbench = useOpenInWorkbench()
  const [sourceId, setSourceId] = useState<string | null>(fixedSource?.id ?? fixedSource?.name ?? initialSource ?? null)
  const sourceName = fixedSource?.name ?? sourceId
  const [newName, setNewName]   = useState('')

  // Auto-suggest "<source>_copy" the first time a source is picked.
  useEffect(() => {
    if (sourceName && !newName) setNewName(`${sourceName}_copy`)
  }, [sourceName, newName])

  // Refresh the list when modal opens — the parent may have a stale cache.
  const { data: freshList = existingProjects } = useQuery({
    queryKey: ['projects'],
    queryFn: projectsApi.list,
    staleTime: 10_000,
  })

  const activeId = lastProjectId !== currentProject ? lastProjectId : null
  const ambiguousActive = !!fixedSource && !activeId && currentProject === fixedSource.name
    && freshList.filter(project => project.name === currentProject).length > 1
  const sourceIsActive = fixedSource && activeId
    ? fixedSource.id === activeId : currentProject === sourceName && !ambiguousActive
  const saveBeforeCopy = 'Save the open project before copying a project with the same name.'

  // Dirty-state probe. Pending undo steps or unsaved results mean work in the
  // CURRENT project that the clone's `projectsApi.load(source)` step will
  // discard (load REPLACES the in-memory network with the source's contents).
  // We warn the user before they hit Clone — the established pattern in this
  // codebase per CLAUDE.md ("POST /api/projects/{name} is a **destructive
  // save**, not a load"). Polling at 3 s matches the AppHeader's badge cadence.
  const { data: undoInfo } = useQuery({
    queryKey: nk(currentProject, 'undoInfo'),
    queryFn: networkApi.undoInfo,
    refetchInterval: 3000,
    staleTime: 0,
  })
  // `unsaved` too: a project that was just solved has depth 0 and unsaved results.
  const dirty = hasUnsaved(undoInfo)
  // How far the clone got: before `load` ran, or when it was refused, the
  // network in memory is still the user's own.
  const loadStage = useRef<'before' | 'loading' | 'loaded'>('before')

  const cloneMut = useMutation({
    mutationFn: async ({ src, dest, overwrite }: { src: string; dest: string; overwrite: boolean }) => {
      // Load source into memory then save under destination. Two-step is
      // simpler than a backend clone endpoint and uses existing primitives.
      // After load(src) the backend is bound to `src`; save(dest, rebind=true)
      // writes the in-memory (src) network under `dest` AND rebinds the backend
      // to `dest` so the post-clone setCurrentProject(dest) below stays in sync
      // — otherwise saving the clone would 409 against the stale `src` binding.
      // expect is omitted: this is a deliberate save-under-a-new-name.
      // force only after the overwrite warning: it also replaces the chat there.
      // Duplicating the open project: its unsaved edits belong in the copy, and
      // load(src) would drop them from memory, so save them first. In a
      // read-only tab they are someone else's: load(src) saves those itself,
      // and this caller's save would be refused.
      loadStage.current = 'before'
      if (currentProject != null) {
        // Read at the click: the polled value can be 3 s old, and a failed
        // read is unknown, never clean.
        let fresh
        try {
          fresh = await networkApi.undoInfo()
        } catch {
          throw new Error(`Could not check “${currentProject}” for unsaved changes. Nothing was changed. Try again.`)
        }
        qc.setQueryData(nk(currentProject, 'undoInfo'), fresh)
        if (hasUnsaved(fresh)) {
          if (ambiguousActive) {
            throw new Error(saveBeforeCopy)
          }
          if (!sourceIsActive && !dirty) {
            // The user has not seen the warning that these would be discarded.
            throw new Error(`“${currentProject}” has unsaved changes. Nothing was changed. Save them first, or duplicate again to discard them.`)
          }
          if (sourceIsActive && !readOnly) await projectsApi.save(currentProject, false, true, currentProject)
        }
      }
      loadStage.current = 'loading'
      await projectsApi.load(src)
      loadStage.current = 'loaded'
      const res = await projectsApi.save(dest, overwrite, true, undefined, true)
      return res
    },
    onSuccess: (res) => {
      // G4 (guided-mode spec §3.4): a new project starts Guided unless the
      // user chose a mode explicitly. First, before any navigation.
      useUIStore.getState().noteNewProjectCreated('clone')
      invalidateNetworkQueries(qc, res.saved)
      setCurrentProject(res.saved)
      setProjectName(res.saved)
      qc.invalidateQueries({ queryKey: ['projects'] })
      appLog('INFO', `Cloned '${sourceName}' → '${res.saved}' via wizard`)
      if (!res.side_files_warning) toast.success(`Cloned to “${res.saved}”`)
      onClose()
      openInWorkbench(res.saved)
    },
    onError: (e: Error) => {
      // Same seam ScenariosPanel/`formatApiDetail` use to read a structured
      // FastAPI detail off an axios error — `e.message` here is only ever
      // axios's generic "Request failed with status code 409", never the
      // server's typed message.
      const detail = (e as { response?: { data?: { detail?: unknown } } }).response?.data?.detail
      const status = (e as { response?: { status?: number } }).response?.status ?? 0
      const msg = formatApiDetail(detail, e.message)

      const refused = status >= 400 && status < 500
      if (loadStage.current === 'before' || (loadStage.current === 'loading' && refused)) {
        // The check, the first save or `load(src)` was refused BEFORE anything
        // was loaded. There is no partial state to recover from, so the
        // "reopen your original project" advice below would be actively wrong
        // here: show the server's own actionable message instead.
        toast.error(`Clone failed: ${msg}`, { duration: 8000 })
        appLog('ERROR', `Clone failed: ${msg}`)
        return
      }

      // Partial-failure note: if load() succeeded but save() didn't, the
      // in-memory network is now the SOURCE, not the original project. The
      // user must open their original to recover. We don't auto-recover here
      // because we can't reliably distinguish "save failed" from "saved
      // partially". Tell the user explicitly.
      toast.error(
        `Clone failed: ${msg.replace(/\.$/, '')}. The in-memory network may now be “${sourceName}”. Reopen your original project to recover.`,
        { duration: 8000 },
      )
      appLog('ERROR', `Clone failed: ${msg}`)
    },
  })

  const trimmed = newName.trim()
  // Overwrite detection. Mirrors BlankTab's `willOverwrite` logic so users
  // see the same yellow banner pattern across tabs. Empty projects count
  // too: they can hold a chat history.
  const destExisting = freshList.find(p => p.name === trimmed)
  const willOverwrite = destExisting !== undefined
  // Will the load step lose unsaved edits to the current project? Only when
  // there's an active project AND it's different from both src/dest AND there
  // are unsaved edits or results. If src === currentProject, the clone saves them
  // to the source first (see cloneMut).
  const mustSaveFirst = dirty && ambiguousActive
  const willDropDirty = dirty && currentProject != null && sourceId != null && !sourceIsActive && !ambiguousActive
  const willSaveSource = dirty && sourceId != null && sourceIsActive
  const canClone = sourceId && trimmed && trimmed !== sourceName && !mustSaveFirst

  return (
    <div className="p-5 flex flex-col gap-4">
      <div>
        <div className="text-[11px] font-bold uppercase tracking-wide text-muted/70 mb-1.5">
          Source project
        </div>
        {fixedSource ? <p className="text-sm text-text">
          {fixedSource.name}{fixedSource.owner_email ? ` · ${fixedSource.owner_email}` : ''}
        </p> : <div className="max-h-40 overflow-y-auto border border-border rounded">
          {freshList.length === 0 ? (
            <div className="px-3 py-4 text-xs text-muted text-center">No projects to clone from.</div>
          ) : (
            freshList.map(p => (
              <button
                key={p.name}
                onClick={() => setSourceId(p.name)}
                className={`w-full flex items-center gap-2 px-3 py-1.5 text-left text-xs transition-colors
                  ${sourceId === p.name ? 'bg-accent/10 text-accent' : 'hover:bg-bg/40 text-text'}`}
              >
                <FolderOpen size={11} className="shrink-0" />
                <span className="flex-1 truncate font-mono">{p.name}</span>
                <span className="text-[10px] text-muted shrink-0">
                  {detailsText(p, `${p.bus_count} buses · ${formatRelativeTime(p.created_at) ?? '—'}`)}
                </span>
              </button>
            ))
          )}
        </div>}
        {willSaveSource && (
          <p className="mt-1.5 text-xs text-muted">
            {sourceName} has unsaved changes: they are saved to {sourceName} first, so both copies keep them.
          </p>
        )}
      </div>

      <label className="flex flex-col gap-1.5">
        <span className="text-xs font-medium text-text">New name</span>
        <input
          type="text"
          value={newName}
          onChange={e => setNewName(e.target.value)}
          disabled={!sourceId}
          placeholder={sourceName ? `${sourceName}_copy` : 'pick a source first'}
          className="px-2.5 py-1.5 text-sm border border-border rounded focus:outline-none focus:border-accent focus:ring-1 focus:ring-accent/20 font-mono disabled:opacity-40"
        />
      </label>

      {/* Warnings (yellow). Two cases worth flagging up-front so the user
          doesn't lose work:
            1. Destination overwrites an existing project.
            2. The current project has unsaved edits that the load step will
               discard (load replaces in-memory state).
          Both surface as the same banner style as BlankTab.willOverwrite. */}
      {willOverwrite && (
        <div className="flex items-start gap-2 px-3 py-2 bg-warn/10 border border-warn/30 rounded text-xs text-warn">
          <AlertTriangle size={13} className="shrink-0 mt-0.5" />
          <span>
            A project named <strong>{trimmed}</strong> already exists{existingHolds(destExisting!)}
            Cloning will <strong>overwrite it</strong>, including its chat history.
          </span>
        </div>
      )}
      {willDropDirty && (
        <div className="flex items-start gap-2 px-3 py-2 bg-warn/10 border border-warn/30 rounded text-xs text-warn">
          <AlertTriangle size={13} className="shrink-0 mt-0.5" />
          <span>
            <strong>{currentProject}</strong> has unsaved changes
            {(undoInfo?.depth ?? 0) > 0 && ` (${undoInfo!.depth} undo step${undoInfo!.depth === 1 ? '' : 's'})`} that will be <strong>discarded</strong> when the source project is loaded.
            Cancel and save first if you want to keep them.
          </span>
        </div>
      )}
      {mustSaveFirst && <p role="alert" className="text-xs text-warn">{saveBeforeCopy}</p>}

      <div className="flex gap-2 pt-2 border-t border-border justify-end -mx-5 px-5">
        <button
          onClick={onClose}
          className="px-3 py-1.5 border border-border rounded text-xs text-muted hover:text-text transition-colors"
        >
          Cancel
        </button>
        <button
          onClick={() => sourceId && canClone && cloneMut.mutate({ src: sourceId, dest: trimmed, overwrite: willOverwrite })}
          disabled={!canClone || cloneMut.isPending}
          className={`px-4 py-1.5 rounded text-xs font-semibold transition-colors disabled:opacity-40 ${
            willOverwrite || willDropDirty
              ? 'bg-warn text-on-status hover:bg-warn/90'
              : 'bg-accent text-on-accent hover:bg-accent/90'
          }`}
        >
          {cloneMut.isPending
            ? 'Cloning…'
            : willOverwrite
            ? 'Overwrite & Clone'
            : willDropDirty
            ? 'Discard changes & clone'
            : willSaveSource
            ? 'Save & clone'
            : 'Duplicate project'}
        </button>
      </div>
    </div>
  )
}


// ── Tab: Study — a planning → dynamics project (gridspine, increment 4) ─────
// A different PROJECT KIND, not a different network: the backend creates a row
// of kind `planning_dynamics` with the study config beside it and no
// network.nc. The form is `StudyConfig` as the driver validates it (a positive
// number of hours and of extreme hours per criterion; a window that is a whole
// number of days; an overlap shorter than the window) — the backend refuses a
// bad config with 422 BEFORE a row exists, and that message is rendered inline.
// Connection studies ([3] in the spec) are not built yet and are not offered.
export const STUDY_DEFAULTS = { hours: 8760, k: 5, window: 168, overlap: 24, screen: true }
const STUDY_INPUT = 'px-2.5 py-1.5 text-sm border border-border rounded focus:outline-none focus:border-accent focus:ring-1 focus:ring-accent/20 font-mono'

function StudyTab({ existingProjects, onClose }: { existingProjects: ProjectInfo[]; onClose: () => void }) {
  const qc = useQueryClient()
  const setCurrentProject = useUIStore(s => s.setCurrentProject)
  const setProjectName    = useUIStore(s => s.setProjectName)
  const setSlidePanel     = useUIStore(s => s.setSlidePanel)
  const [name, setName] = useState('')
  const [hours, setHours] = useState(String(STUDY_DEFAULTS.hours))
  const [k, setK] = useState(String(STUDY_DEFAULTS.k))
  const [window_, setWindow] = useState(String(STUDY_DEFAULTS.window))
  const [overlap, setOverlap] = useState(String(STUDY_DEFAULTS.overlap))
  const [screen, setScreen] = useState(STUDY_DEFAULTS.screen)
  const [error, setError] = useState<string | null>(null)
  const trimmed = name.trim()
  const taken = existingProjects.some(p => p.name === trimmed)

  const create = useMutation({
    mutationFn: async () => {
      const res = await gridspineApi.createStudy(trimmed, {
        hours: Number(hours), k: Number(k), window: Number(window_), overlap: Number(overlap), screen,
      })
      await projectsApi.activate(res.id)
      return res
    },
    onSuccess: (res) => {
      // G4 (guided-mode spec §3.4, literal): a study is a new project too.
      useUIStore.getState().noteNewProjectCreated('study')
      qc.invalidateQueries({ queryKey: ['projects'] })
      setCurrentProject(res.name, res.id)
      setProjectName(res.name)
      setSlidePanel('gridspine')
      appLog('INFO', `Created planning → dynamics study '${res.name}' (${res.config.hours} h, k=${res.config.k})`)
      toast.success(`Created study “${res.name}”`)
      onClose()
    },
    onError: (e: unknown) => {
      const detail = (e as { response?: { data?: { detail?: unknown } } })?.response?.data?.detail
      setError(formatApiDetail(detail, (e as Error)?.message ?? 'Could not create the study'))
    },
  })

  const canSubmit = trimmed.length > 0 && !taken && !create.isPending

  return (
    <form
      className="p-4 flex flex-col gap-3"
      onSubmit={e => { e.preventDefault(); if (canSubmit) { setError(null); create.mutate() } }}
    >
      <p className="text-[12px] text-muted">
        A planning → dynamics study: a year of unit commitment, the extreme hours ranked and
        screened (N-1/N-2, fault levels), and PowerFactory handoff bundles. This project kind has
        no network canvas — its results open in the Planning → dynamics panel.
      </p>
      <label className="flex flex-col gap-1 text-[12px]">
        <span className="text-muted">Study name</span>
        <input className={STUDY_INPUT} value={name} onChange={e => setName(e.target.value)} autoFocus aria-label="Study name" />
        {taken && <span className="text-[11px] text-danger">A project with this name already exists.</span>}
      </label>
      <div className="grid grid-cols-2 gap-3">
        <label className="flex flex-col gap-1 text-[12px]"><span className="text-muted">Hours</span>
          <input className={STUDY_INPUT} type="number" min={1} value={hours} onChange={e => setHours(e.target.value)} aria-label="Hours" /></label>
        <label className="flex flex-col gap-1 text-[12px]"><span className="text-muted">Extreme hours per criterion (k)</span>
          <input className={STUDY_INPUT} type="number" min={1} value={k} onChange={e => setK(e.target.value)} aria-label="k" /></label>
        <label className="flex flex-col gap-1 text-[12px]"><span className="text-muted">UC window (hours, whole days)</span>
          <input className={STUDY_INPUT} type="number" min={24} step={24} value={window_} onChange={e => setWindow(e.target.value)} aria-label="Window" /></label>
        <label className="flex flex-col gap-1 text-[12px]"><span className="text-muted">UC overlap (hours)</span>
          <input className={STUDY_INPUT} type="number" min={0} value={overlap} onChange={e => setOverlap(e.target.value)} aria-label="Overlap" /></label>
      </div>
      <label className="flex items-center gap-2 text-[12px]">
        <input type="checkbox" checked={screen} onChange={e => setScreen(e.target.checked)} aria-label="Screen contingencies" />
        <span>Screen N-1/N-2, fault levels and SCR on the selected hours</span>
      </label>
      {error && <p className="text-[11px] text-danger" role="alert">{error}</p>}
      <div className="flex justify-end gap-2">
        <button type="button" onClick={onClose} className="px-3 py-1.5 text-[12px] text-muted hover:text-text">Cancel</button>
        <button type="submit" disabled={!canSubmit}
          className="px-3 py-1.5 text-[12px] rounded bg-accent text-on-accent disabled:opacity-40">
          {create.isPending ? 'Creating…' : 'Create study'}
        </button>
      </div>
    </form>
  )
}


// ── Tab: Decision study — question cards (guided investment study, plan S8) ──
// The questions, their availability and "Start" are `useDecisionEntry`'s,
// shared with Guided's Start card (U3).
function DecisionTab({ existingProjects, onClose, onStarted, onBlank }: {
  existingProjects: ProjectInfo[]
  onClose: () => void
  onStarted?: () => void
  onBlank: () => void
}) {
  const currentProject = useUIStore(s => s.currentProject)
  const path = existingProjects.find(p => p.name === currentProject)?.name ?? existingProjects[0]?.name ?? null
  const { reason, ready, start } = useDecisionEntry(path)

  const startOne = (q: GuidedQuestion) => {
    if (!start(q)) return
    onClose()
    onStarted?.()
  }

  return (
    <div className="p-5 flex flex-col gap-3">
      <p className="text-[12px] text-muted">
        Start from the question you want answered. The study builds its own project, runs the options for you and
        writes a report; the Expert view (the canvas) stays one click away.
      </p>
      {reason && <p data-testid="decision-reason" className="text-[11px] text-warn">{reason}</p>}
      <div className="grid grid-cols-2 gap-3">
        {GUIDED_QUESTIONS.map(q => (
          <div key={q.id} className="border border-border rounded-lg p-3.5 flex flex-col gap-2">
            <span className="text-sm font-semibold text-text">{q.title}</span>
            <span className="text-[11px] text-muted leading-relaxed">{q.blurb}</span>
            <button type="button" onClick={() => startOne(q)} disabled={!ready} aria-label={`Start: ${q.title}`}
              className="self-start px-3 py-1.5 text-[12px] rounded bg-accent text-on-accent disabled:opacity-40">
              Start
            </button>
          </div>
        ))}
        <div className="border border-border rounded-lg p-3.5 flex flex-col gap-2">
          <span className="text-sm font-semibold text-text">Open a blank model</span>
          <span className="text-[11px] text-muted leading-relaxed">
            Your own question: build the network yourself on the canvas. Other guided questions are not in this version.
          </span>
          <button type="button" onClick={onBlank} className="self-start px-3 py-1.5 text-[12px] rounded border border-border">
            Blank project
          </button>
        </div>
      </div>
    </div>
  )
}
