import { useCallback, useEffect, useMemo, useRef, useState, type MouseEvent, type ReactNode } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link, useNavigate } from 'react-router-dom'
import { BookOpen, Copy as CopyIcon, FilePlus, FolderInput, Scale, Upload } from 'lucide-react'
import toast from 'react-hot-toast'
import { projectsApi, type UnclaimedProject } from '../api/projects'
import { networkApi } from '../api/network'
import type { ProjectInfo } from '../api/types'
import { useAuth } from '../auth/AuthProvider'
import { useAuthMode } from '../auth/AuthModeProvider'
import { redirectAfterLogout } from '../auth/logoutRedirect'
import { getPostLoginPath } from '../auth/resume'
import AssistantDock from '../components/AssistantDock'
import NewProjectWizard, { type NewProjectTab } from '../layout/NewProjectWizard'
import { CREATE_LABEL, DECISION_DESKTOP_ONLY } from '../layout/newProjectVocabulary'
import DecisionStudiesEntry from './decision/DecisionStudiesEntry'
import { useUIStore } from '../store/uiStore'
import { appLog } from '../store/simulationStore'
import { formatRelativeTime, invalidateNetworkQueries } from '../utils/projectActions'
import { DETAILS_UNREADABLE } from '../utils/projectDetails'
import { resolveScenType } from '../utils/scenarioType'
import { viewerBannerMessage } from '../utils/viewerAccess'
import { DeleteProjectDialog, InlineRename, ProjectCardMenu } from './projectsHome/ProjectCardMenu'
import { hasAdminConsoleAccess } from './admin/helpers'
import { WorkbookImportHost } from '../components/workbook/WorkbookImportDialog'
import { ModelImportHost } from '../components/workbook/ModelImportDialog'
import {
  countScenarios,
  findProjectByIdentifier,
  formatCount,
  isRootProject,
  projectIdentifiers,
  projectKindLabel,
  scenarioCountLabel,
  shouldShowImportSection,
  shouldShowResume,
  sortProjectsByRecency,
  sortUnclaimedRows,
} from './projectsHome'

// Long enough for the card lift + overlay fade to read as a handoff, short
// enough that it never feels like latency.
const LAUNCH_MS = 320

const PROJECTS_KEY = ['projects']
const UNCLAIMED_KEY = ['projects', 'unclaimed']

const FOCUS_RING
  = 'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--brand-accent-soft)] '
  + 'focus-visible:ring-offset-2 focus-visible:ring-offset-[var(--brand-bg)]'

const PRIMARY_BUTTON
  = 'inline-flex items-center justify-center gap-2 rounded-[14px] '
  // `image:` hint is load-bearing. Tailwind reads a bare `bg-[var(--x)]` as a
  // background-COLOR, and a gradient is not a valid colour — so the button
  // rendered with no fill at all (near-black label on transparent, plus the
  // shadow glow). The hint forces background-image.
  + 'bg-[image:var(--brand-accent-gradient)] px-4 py-2.5 text-sm font-bold '
  + 'text-[var(--brand-on-accent)] shadow-[var(--brand-accent-glow)] transition '
  + 'hover:brightness-105 motion-safe:hover:-translate-y-px '
  + 'disabled:cursor-not-allowed disabled:opacity-60 disabled:shadow-none '
  + `disabled:hover:translate-y-0 ${FOCUS_RING}`

const GHOST_BUTTON
  = 'inline-flex items-center justify-center gap-2 rounded-[14px] border border-[var(--brand-line)] '
  + 'bg-[color-mix(in_srgb,var(--brand-surface)_60%,transparent)] px-4 py-2.5 text-sm font-medium text-[var(--brand-ink)] transition '
  + `hover:border-[color-mix(in_srgb,var(--brand-accent)_45%,transparent)] hover:bg-[color-mix(in_srgb,var(--brand-surface-2)_85%,transparent)] ${FOCUS_RING}`

const GLASS_PANEL
  = 'rounded-[24px] border border-[var(--brand-line)] bg-[color-mix(in_srgb,var(--brand-surface)_78%,transparent)] '
  + 'shadow-[var(--brand-card-shadow)] '
  + 'backdrop-blur-[26px]'

// The four "Workspace" actions, moved here from the workbench sidebar. They
// map 1:1 onto NewProjectWizard's tabs — the wizard already implements all of
// them, so this band opens it on the right tab rather than reimplementing the
// flows. Creating a project belongs to the workspace, not to whatever network
// happens to be resident in the workbench.
const START_ACTIONS: ReadonlyArray<{
  tab: NewProjectTab
  label: string
  hint: string
  Icon: typeof FilePlus
}> = [
  { tab: 'blank', label: CREATE_LABEL.blank, hint: 'Start from an empty network', Icon: FilePlus },
  { tab: 'template', label: CREATE_LABEL.template, hint: 'Bundled starter networks', Icon: BookOpen },
  { tab: 'file', label: CREATE_LABEL.file, hint: 'Project file, PSS/E, PowerFactory, PLEXOS', Icon: Upload },
  { tab: 'clone', label: CREATE_LABEL.clone, hint: 'Fork one you can access', Icon: CopyIcon },
  // S8: a question-first decision study (its own project; the intake opens in
  // the workbench's decision panel).
  { tab: 'decision', label: CREATE_LABEL.decision, hint: 'Do I need a battery? Get a yes/no and a report', Icon: Scale },
]

// DESKTOP ONLY, appended to the grid in local mode. The route behind it
// takes a server-side path, so it 404s when auth is on — and a card that
// cannot work is the defect the "Open admin" button already was.
const FOLDER_STARTER = {
  tab: 'folder' as const,
  label: CREATE_LABEL.folder,
  hint: 'Bring in pre-desktop projects',
  Icon: FolderInput,
}

interface RowFeedback {
  tone: 'ok' | 'error'
  message: string
  warnings: string[]
}

function projectKey(project: ProjectInfo): string {
  return project.id ?? project.name
}

function projectHref(project: ProjectInfo): string {
  return getPostLoginPath(project.id ?? project.name)
}

function prefersReducedMotion(): boolean {
  if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return false
  try {
    return window.matchMedia('(prefers-reduced-motion: reduce)').matches
  } catch {
    return false
  }
}

function errorDetail(error: unknown, fallback: string): string {
  const detail = (error as { response?: { data?: { detail?: unknown } } })?.response?.data?.detail
  if (typeof detail === 'string' && detail.trim()) return detail
  const message = (error as { message?: unknown })?.message
  return typeof message === 'string' && message.trim() ? message : fallback
}

function Eyebrow({ children, pulse = false }: { children: ReactNode; pulse?: boolean }) {
  return (
    <span className="inline-flex items-center gap-2 rounded-full border border-[var(--brand-line)] bg-[color-mix(in_srgb,var(--brand-surface)_55%,transparent)] px-3 py-1.5 text-[11px] uppercase tracking-[0.14em] text-[var(--brand-ink-dim)]">
      {pulse && (
        <span
          aria-hidden="true"
          className="h-[7px] w-[7px] rounded-full bg-[var(--brand-accent)] shadow-[0_0_10px_color-mix(in_srgb,var(--brand-accent)_90%,transparent)] motion-safe:animate-pulse"
        />
      )}
      {children}
    </span>
  )
}

function Badge({
  children,
  title,
  tone = 'neutral',
}: {
  children: ReactNode
  title?: string
  tone?: 'neutral' | 'mint' | 'warn'
}) {
  const tones = {
    neutral: 'border-[var(--brand-line)] bg-[color-mix(in_srgb,var(--brand-ink)_5%,transparent)] text-[var(--brand-ink-dim)]',
    mint: 'border-[color-mix(in_srgb,var(--brand-accent)_35%,transparent)] bg-[color-mix(in_srgb,var(--brand-accent)_12%,transparent)] text-[var(--brand-accent-soft)]',
    warn: 'border-[color-mix(in_srgb,var(--brand-warn)_35%,transparent)] bg-[color-mix(in_srgb,var(--brand-warn)_12%,transparent)] text-[var(--brand-warn)]',
  }
  return (
    <span
      className={`inline-flex shrink-0 items-center gap-1 rounded-full border px-2.5 py-1 text-[11px] font-medium ${tones[tone]}`}
      title={title}
    >
      {children}
    </span>
  )
}

function StatChips({ project, scenarios }: { project: ProjectInfo; scenarios: number }) {
  const created = formatRelativeTime(project.created_at)
  const scenarioLabel = scenarioCountLabel(scenarios)
  return (
    <div className="flex flex-wrap items-center gap-2 text-xs text-[var(--brand-ink-dim)]">
      {/* First, because it changes what every other chip MEANS: a missing
          project reports zero buses and zero snapshots, which is exactly what
          a brand-new project reports. */}
      {project.missing && (
        <span
          className="inline-flex items-center rounded-full border border-[color-mix(in_srgb,var(--brand-accent)_45%,transparent)] bg-[color-mix(in_srgb,var(--brand-accent)_12%,transparent)] px-2.5 py-1 font-medium text-[var(--brand-accent-soft)]"
          title="This project's folder is no longer on disk. It was probably deleted or moved outside the app."
        >
          Files missing
        </span>
      )}
      {project.details_unreadable ? (
        <span
          className="inline-flex items-center rounded-full border border-[color-mix(in_srgb,var(--brand-accent)_45%,transparent)] bg-[color-mix(in_srgb,var(--brand-accent)_12%,transparent)] px-2.5 py-1 font-medium text-[var(--brand-accent-soft)]"
          title="Open it to see what is wrong."
        >
          {DETAILS_UNREADABLE}
        </span>
      ) : (
        <>
          <span className="inline-flex items-center rounded-full border border-[var(--brand-line)] bg-[color-mix(in_srgb,var(--brand-ink)_4%,transparent)] px-2.5 py-1">
            {formatCount(project.bus_count, 'bus', 'buses')}
          </span>
          <span className="inline-flex items-center rounded-full border border-[var(--brand-line)] bg-[color-mix(in_srgb,var(--brand-ink)_4%,transparent)] px-2.5 py-1">
            {formatCount(project.snapshot_count, 'snapshot', 'snapshots')}
          </span>
        </>
      )}
      {scenarioLabel && (
        <span className="inline-flex items-center rounded-full border border-[var(--brand-line)] bg-[color-mix(in_srgb,var(--brand-ink)_4%,transparent)] px-2.5 py-1">
          {scenarioLabel}
        </span>
      )}
      {created && <span className="text-[var(--brand-ink-dim)]">Created {created}</span>}
    </div>
  )
}

export default function ProjectsHomePage() {
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const lastProjectId = useUIStore(s => s.lastProjectId)
  const dark = useUIStore(s => s.theme) === 'dark'
  const setCurrentProject = useUIStore(s => s.setCurrentProject)
  const setProjectName = useUIStore(s => s.setProjectName)
  const addTab = useUIStore(s => s.addTab)
  const { logout, user } = useAuth()
  const { authEnabled } = useAuthMode()
  const [launching, setLaunching] = useState<{ key: string; name: string } | null>(null)
  const [importing, setImporting] = useState<readonly string[]>([])
  const [feedback, setFeedback] = useState<Record<string, RowFeedback>>({})
  const [wizardTab, setWizardTab] = useState<NewProjectTab | null>(null)
  const [duplicateOf, setDuplicateOf] = useState<string | undefined>(undefined)
  const [renamingKey, setRenamingKey] = useState<string | null>(null)
  const [deleting, setDeleting] = useState<ProjectInfo | null>(null)
  const launchTimer = useRef<number | null>(null)

  const { data: projects = [], isLoading } = useQuery({
    queryKey: PROJECTS_KEY,
    queryFn: projectsApi.list,
    staleTime: 10_000,
  })
  // Resolves to `[]` when the backend has no unclaimed bundles AND when the
  // endpoint is missing (auth disabled) — either way the section stays hidden.
  // Not issued at all in local mode: the route does not exist there, and the
  // axios client logs the 404 before listUnclaimed swallows it (bug 7).
  const { data: unclaimed = [] } = useQuery({
    queryKey: UNCLAIMED_KEY,
    queryFn: projectsApi.listUnclaimed,
    staleTime: 10_000,
    retry: false,
    enabled: authEnabled,
  })

  const rootProjects = useMemo(
    () => sortProjectsByRecency(projects.filter(isRootProject)),
    [projects],
  )
  const unclaimedRows = useMemo(() => sortUnclaimedRows(unclaimed), [unclaimed])
  // A successful import deletes the row it started from, so its confirmation
  // (and any warnings) is rendered at section level instead of on the row.
  const imported = useMemo(
    () => Object.entries(feedback).filter(([, result]) => result.tone === 'ok'),
    [feedback],
  )
  const accessibleIds = useMemo(
    () => projects.flatMap(projectIdentifiers),
    [projects],
  )
  const resumeProject = useMemo(
    () => findProjectByIdentifier(projects, lastProjectId),
    [lastProjectId, projects],
  )
  const showResume = shouldShowResume({ lastId: lastProjectId, accessibleIds })

  useEffect(() => () => {
    if (launchTimer.current !== null) window.clearTimeout(launchTimer.current)
  }, [])

  // Keeps the click a real link navigation for modified clicks (new tab,
  // download, middle click) and only takes over the plain case, where the
  // transition plays before the same href is pushed.
  const openProject = useCallback((event: MouseEvent<HTMLAnchorElement>, project: ProjectInfo) => {
    if (event.defaultPrevented) return
    if (event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return
    const href = projectHref(project)
    event.preventDefault()
    if (prefersReducedMotion()) {
      navigate(href)
      return
    }
    try {
      if (launchTimer.current !== null) window.clearTimeout(launchTimer.current)
      setLaunching({ key: projectKey(project), name: project.name })
      launchTimer.current = window.setTimeout(() => navigate(href), LAUNCH_MS)
    } catch {
      // The transition is decorative — never let it strand the user here.
      navigate(href)
    }
  }, [navigate])

  const importProject = useMutation({
    mutationFn: projectsApi.importUnclaimed,
    onMutate: (name: string) => {
      setImporting(current => [...current, name])
      setFeedback(({ [name]: _dropped, ...rest }) => rest)
    },
    onSuccess: async (result, name) => {
      const extra = Math.max(0, result.claimed.length - 1)
      const scenarios = extra > 0 ? ` with ${formatCount(extra, 'scenario', 'scenarios')}` : ''
      setFeedback(current => ({
        ...current,
        [name]: {
          tone: 'ok',
          message: `Imported “${result.root.name}”${scenarios} into your workspace.`,
          warnings: result.warnings,
        },
      }))
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: PROJECTS_KEY }),
        queryClient.invalidateQueries({ queryKey: UNCLAIMED_KEY }),
      ])
    },
    onError: (error, name) => {
      setFeedback(current => ({
        ...current,
        [name]: {
          tone: 'error',
          message: errorDetail(error, `Could not import “${name}”.`),
          warnings: [],
        },
      }))
    },
    onSettled: (_data, _error, name) => {
      setImporting(current => current.filter(pending => pending !== name))
    },
  })

  // "Blank" tab handler. The wizard's other three tabs drive their own
  // mutations and then call onClose, so this only covers create-empty. Mirrors
  // the sidebar's newProjectMut, minus the save-the-active-project step: on
  // this page nothing is resident in the workbench yet.
  const createBlank = useMutation({
    mutationFn: async ({ name, overwrite }: { name: string; overwrite: boolean }) => {
      await networkApi.resetNetwork()
      await projectsApi.save(name, overwrite) // force only after the wizard's overwrite warning
      return name
    },
    onSuccess: (name: string) => {
      // G4 (guided-mode spec §3.4): a new project starts Guided unless the
      // user chose a mode explicitly. First, before the navigation below.
      useUIStore.getState().noteNewProjectCreated('blank')
      invalidateNetworkQueries(queryClient, name)
      addTab(name)
      setCurrentProject(name)
      setProjectName(name)
      setWizardTab(null)
      appLog('INFO', `New project created: ${name}`)
      navigate(getPostLoginPath(name))
    },
    onError: (error: Error) => {
      toast.error(`Failed to create project: ${error.message}`)
      appLog('ERROR', `New project failed: ${error.message}`)
    },
  })

  // The template / file / clone tabs land the project on the backend and then
  // close. Refresh the list so the new root shows up in the grid below rather
  // than leaving the user staring at a stale page.
  const closeWizard = useCallback(() => {
    setWizardTab(null)
    setDuplicateOf(undefined)
    queryClient.invalidateQueries({ queryKey: PROJECTS_KEY })
  }, [queryClient])

  // The assistant's no-project greeting offers "Open project" and "New
  // project" by dispatching CustomEvents rather than reaching across the
  // layout tree. The listener for that bridge lives in Sidebar — which does
  // NOT render here. So the moment the dock arrived on this page, both
  // buttons became dead controls on the front door and nowhere else. This is
  // the same bridge, terminated locally.
  //
  // The picker event has no picker to open here: this page IS the project
  // list, so "show me my projects" resolves to bringing that list into view.
  useEffect(() => {
    const onNewProject = () => setWizardTab('blank')
    const onOpenPicker = () => {
      document.getElementById('projects-heading')?.scrollIntoView({
        behavior: 'smooth', block: 'start',
      })
    }
    window.addEventListener('chat:open-new-project-wizard', onNewProject)
    window.addEventListener('chat:open-project-picker', onOpenPicker)
    return () => {
      window.removeEventListener('chat:open-new-project-wizard', onNewProject)
      window.removeEventListener('chat:open-project-picker', onOpenPicker)
    }
  }, [])

  async function handleLogout() {
    await logout()
    redirectAfterLogout()
  }

  return (
    // The home follows the workspace theme (ui-modern 04): `data-pypsa-surface`
    // is `brand-dark` (pins the dark token ramp, see index.css) or
    // `brand-light` (maps the `--brand-*` names onto the light tokens), so
    // token-driven children like NewProjectWizard follow it too.
    // The assistant is a COLUMN here, not an overlay: `/` redirects to this
    // page, so it is the first screen of every session and was the one screen
    // with no assistant at all (the dock is mounted by App.tsx, which only
    // renders at `/app`). It sits inside the surface subtree on purpose —
    // the dock is token-driven, so mounting it outside would render a
    // panel in the wrong theme. See ProjectsHomePage.assistant.test.tsx.
    <div
      className={`flex h-dvh overflow-hidden bg-[var(--brand-bg)] text-[var(--brand-ink)] ${dark ? '[color-scheme:dark]' : '[color-scheme:light]'}`}
      data-pypsa-surface={dark ? 'brand-dark' : 'brand-light'}
    >
    <div className="relative flex-1 min-w-0 overflow-y-auto">
      <style>{`
        @keyframes pypsaFadeIn { from { opacity: 0 } to { opacity: 1 } }
        @keyframes pypsaRise { from { opacity: 0; transform: translateY(10px) } to { opacity: 1; transform: none } }
        .pypsa-fade-in { animation: pypsaFadeIn 160ms ease-out both; }
        .pypsa-rise { animation: pypsaRise 340ms cubic-bezier(0.22, 1, 0.36, 1) both; }
        @media (prefers-reduced-motion: reduce) {
          .pypsa-fade-in, .pypsa-rise { animation: none; }
        }
      `}</style>

      <div aria-hidden="true" className="pointer-events-none fixed inset-0">
        <div className={`absolute inset-0 bg-[url('/img/login-bg.jpg')] bg-cover ${dark ? '' : 'hidden'} bg-[center_55%] opacity-[0.34] blur-[1px] brightness-[1.25] saturate-[1.15]`} />
        <div className="absolute inset-0 bg-[radial-gradient(1100px_700px_at_10%_-10%,color-mix(in_srgb,var(--brand-accent)_12%,transparent),transparent_62%),linear-gradient(180deg,color-mix(in_srgb,var(--brand-bg)_82%,transparent)_0%,color-mix(in_srgb,var(--brand-bg)_62%,transparent)_42%,color-mix(in_srgb,var(--brand-bg)_90%,transparent)_100%)]" />
        <div className="absolute inset-0 [background-image:linear-gradient(color-mix(in_srgb,var(--brand-accent)_5%,transparent)_1px,transparent_1px),linear-gradient(90deg,color-mix(in_srgb,var(--brand-accent)_5%,transparent)_1px,transparent_1px)] [background-size:64px_64px] [mask-image:radial-gradient(900px_620px_at_18%_0%,#000_0%,transparent_78%)]" />
      </div>

      <div className="relative mx-auto flex w-full max-w-6xl flex-col gap-8 px-4 pb-20 pt-6 sm:px-6 sm:pt-8 lg:px-8">
        <header className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
          <div className="flex items-center gap-3">
            <span
              aria-hidden="true"
              className="grid h-9 w-9 shrink-0 place-items-center rounded-[11px] bg-[linear-gradient(140deg,var(--brand-accent),var(--brand-accent-deeper)_70%)] text-sm font-black text-[var(--brand-on-accent)] shadow-[0_8px_28px_color-mix(in_srgb,var(--brand-accent)_35%,transparent)]"
            >
              P
            </span>
            <div className="min-w-0 leading-tight">
              <div className="text-[15px] font-bold tracking-[-0.01em]">
                <span className="text-[var(--brand-accent)]">PyPSA</span> Studio
              </div>
              <div className="truncate text-xs text-[var(--brand-ink-dim)]">
                {user?.email ?? 'Local session'}
              </div>
            </div>
          </div>
          <nav aria-label="Account" className="flex flex-wrap items-center gap-2">
            <button className={PRIMARY_BUTTON} onClick={() => setWizardTab('blank')} type="button">
              New project
            </button>
            {/* `authEnabled` FIRST, for the same reason as Sign out below.
                Local mode synthesizes an admin identity (`localAdminUser()`
                sets `is_super_admin: true`), so `hasAdminConsoleAccess` is
                true in the desktop app and cannot hide this on its own — while
                the backend does not mount `routers/admin.py` at all there, so
                every admin route 404s. Found on screen in the packaged app:
                the first thing that looks like a feature was a dead end. */}
            {authEnabled && hasAdminConsoleAccess(user) && (
              <Link className={GHOST_BUTTON} to="/admin">
                Open admin
              </Link>
            )}
            {/* Only when there IS a session. With auth off, logout() is a
                no-op and redirectAfterLogout() lands back here — the button
                just appeared broken. */}
            {authEnabled && (
              <button className={GHOST_BUTTON} onClick={handleLogout} type="button">
                Sign out
              </button>
            )}
          </nav>
        </header>

        <div className="space-y-3">
          <Eyebrow>Your workspace</Eyebrow>
          <h1 className="text-3xl font-semibold tracking-[-0.035em] sm:text-[2.6rem] sm:leading-[1.05]">
            Projects
          </h1>
          <p className="max-w-[52ch] text-sm leading-6 text-[var(--brand-ink-dim)]">
            Pick up the study you were last in, open any root project you can access, or bring in
            work that was saved before accounts existed.
          </p>
        </div>

        {showResume && resumeProject && (
          <section
            aria-labelledby="resume-heading"
            className={`pypsa-rise relative overflow-hidden p-6 sm:p-8 ${GLASS_PANEL}`}
          >
            <div
              aria-hidden="true"
              className="pointer-events-none absolute -right-24 -top-28 h-64 w-64 rounded-full bg-[radial-gradient(circle,color-mix(in_srgb,var(--brand-accent)_20%,transparent),transparent_70%)]"
            />
            <div className="relative flex flex-col gap-6 lg:flex-row lg:items-end lg:justify-between">
              <div className="min-w-0 space-y-3">
                <Eyebrow pulse>Continue where you left off</Eyebrow>
                <h2
                  className="truncate text-[1.75rem] font-semibold tracking-[-0.035em] sm:text-4xl"
                  id="resume-heading"
                >
                  {resumeProject.name}
                </h2>
                <p className="text-sm text-[var(--brand-ink-dim)]">{projectKindLabel(resumeProject)}</p>
                <StatChips
                  project={resumeProject}
                  scenarios={countScenarios(projects, resumeProject.name)}
                />
              </div>
              <Link
                className={`${PRIMARY_BUTTON} w-full px-6 py-3 lg:w-auto`}
                onClick={event => openProject(event, resumeProject)}
                to={projectHref(resumeProject)}
              >
                Resume project
                <span aria-hidden="true">→</span>
              </Link>
            </div>
          </section>
        )}

        <section aria-labelledby="projects-heading" className="space-y-4">
          <div className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
            <div className="space-y-2">
              <h2 className="text-xl font-semibold tracking-[-0.02em] sm:text-2xl" id="projects-heading">
                Projects you can open
              </h2>
            </div>
            {rootProjects.length > 0 && (
              <span className="text-xs uppercase tracking-[0.14em] text-[var(--brand-ink-dim)]">
                {formatCount(rootProjects.length, 'project', 'projects')}
              </span>
            )}
          </div>

          {/* The grid itself stays out of the live region — announcing every
              card on each refetch would bury the state change. */}
          <p aria-live="polite" className="sr-only">
            {isLoading
              ? 'Loading your projects.'
              : rootProjects.length === 0
                ? 'No saved root projects yet.'
                : `${formatCount(rootProjects.length, 'project', 'projects')} available.`}
          </p>

          <div>
            {isLoading ? (
              <div className="rounded-[20px] border border-dashed border-[var(--brand-line)] bg-[color-mix(in_srgb,var(--brand-surface)_50%,transparent)] px-5 py-8 text-sm text-[var(--brand-ink-dim)]">
                Loading accessible projects…
              </div>
            ) : rootProjects.length === 0 ? (
              <div className="rounded-[20px] border border-dashed border-[var(--brand-line)] bg-[color-mix(in_srgb,var(--brand-surface)_50%,transparent)] px-5 py-8 text-sm text-[var(--brand-ink-dim)]">
                No saved root projects yet.{' '}
                <button
                  className={`font-medium text-[var(--brand-ink)] underline underline-offset-4 hover:text-[var(--brand-accent)] ${FOCUS_RING} rounded-sm`}
                  onClick={() => setWizardTab('blank')}
                  type="button"
                >
                  Start a new project
                </button>{' '}
                to create your first workspace.
              </div>
            ) : (
              <ul className="grid list-none gap-3 p-0 sm:grid-cols-2 xl:grid-cols-3">
                {rootProjects.map((project) => {
                  const key = projectKey(project)
                  const isLaunching = launching?.key === key
                  return (
                    <li key={key}>
                      <article
                        className={`group relative flex h-full flex-col justify-between gap-4 rounded-[20px] border p-5 backdrop-blur-[18px] transition duration-200 ${
                          isLaunching
                            ? 'border-[color-mix(in_srgb,var(--brand-accent)_55%,transparent)] bg-[color-mix(in_srgb,var(--brand-surface-2)_90%,transparent)] shadow-[0_0_0_1px_color-mix(in_srgb,var(--brand-accent)_35%,transparent),var(--brand-card-shadow)] motion-safe:-translate-y-1 motion-safe:scale-[1.015]'
                            : 'border-[var(--brand-line)] bg-[color-mix(in_srgb,var(--brand-surface)_70%,transparent)] shadow-[0_18px_50px_color-mix(in_srgb,var(--brand-ink)_14%,transparent)] hover:border-[color-mix(in_srgb,var(--brand-accent)_40%,transparent)] hover:bg-[color-mix(in_srgb,var(--brand-surface-2)_82%,transparent)] motion-safe:hover:-translate-y-0.5'
                        }`}
                      >
                        <div className="space-y-3">
                          <div className="flex items-start justify-between gap-2">
                            {renamingKey === key ? (
                              <InlineRename project={project} onDone={() => setRenamingKey(null)} />
                            ) : (
                              <h3 className="min-w-0 break-words text-lg font-semibold tracking-[-0.02em]">
                                {project.name}
                              </h3>
                            )}
                            <span className="flex shrink-0 items-center gap-1.5">
                              {project.project_kind === 'planning_dynamics' && (
                                <Badge tone="mint" title="Planning → dynamics study">Study</Badge>
                              )}
                              {project.my_access === 'view' && (
                                <Badge
                                  title={viewerBannerMessage(project.owner_email ?? null)}
                                >
                                  View only
                                </Badge>
                              )}
                              <Badge>Root</Badge>
                              <ProjectCardMenu
                                project={project}
                                onOpen={() => navigate(projectHref(project))}
                                onRename={() => setRenamingKey(key)}
                                onDuplicate={() => { setDuplicateOf(project.name); setWizardTab('clone') }}
                                onDelete={() => setDeleting(project)}
                              />
                            </span>
                          </div>
                          <StatChips
                            project={project}
                            scenarios={countScenarios(projects, project.name)}
                          />
                        </div>
                        {/* No open affordance when the files are gone — the
                            request 404s, and an inviting card that fails is
                            worse than one that explains itself. The whole-card
                            <Link> goes with it, or the card stays clickable
                            while only the label changes. */}
                        {project.missing ? (
                          <span className="text-sm font-medium text-[var(--brand-ink-dim)]">
                            Folder not found — delete this entry, or restore the folder
                          </span>
                        ) : (
                          <>
                            <span
                              aria-hidden="true"
                              className="inline-flex items-center gap-2 text-sm font-medium text-[var(--brand-accent-soft)] transition group-hover:gap-3"
                            >
                              {isLaunching ? 'Opening…' : 'Open project'}
                              <span>→</span>
                            </span>
                            <Link
                              className={`absolute inset-0 rounded-[20px] ${FOCUS_RING}`}
                              onClick={event => openProject(event, project)}
                              to={projectHref(project)}
                            >
                              <span className="sr-only">Open {project.name}</span>
                            </Link>
                          </>
                        )}
                      </article>
                    </li>
                  )
                })}
              </ul>
            )}
          </div>
        </section>

        {/* Plan F1-F, F2: the studies of the last open decision study's own
            project (a study is not in the project the workbench reopens). */}
        <DecisionStudiesEntry className={`p-5 sm:p-7 ${GLASS_PANEL}`} />

        <section aria-labelledby="start-heading" className="space-y-4">
          <div className="space-y-2">
            <h2 className="text-xl font-semibold tracking-[-0.02em] sm:text-2xl" id="start-heading">
              Start a project
            </h2>
          </div>
          <ul className="grid list-none gap-3 p-0 sm:grid-cols-2 xl:grid-cols-4">
            {(authEnabled ? START_ACTIONS : [...START_ACTIONS, FOLDER_STARTER])
              .map(({ tab, label, hint, Icon }) => {
              // A decision study runs only in the desktop app for now (P4):
              // say so on the card instead of failing after the click.
              const desktopOnly = tab === 'decision' && authEnabled
              return (
              <li key={tab}>
                <button
                  disabled={desktopOnly}
                  className={`group flex h-full w-full flex-col items-start gap-2 rounded-[18px] border border-[var(--brand-line)] bg-[color-mix(in_srgb,var(--brand-surface)_70%,transparent)] p-4 text-left backdrop-blur-[18px] transition duration-200 hover:border-[color-mix(in_srgb,var(--brand-accent)_40%,transparent)] hover:bg-[color-mix(in_srgb,var(--brand-surface-2)_85%,transparent)] motion-safe:hover:-translate-y-0.5 disabled:cursor-not-allowed disabled:opacity-60 disabled:hover:translate-y-0 ${FOCUS_RING}`}
                  onClick={() => setWizardTab(tab)}
                  type="button"
                >
                  <Icon aria-hidden="true" className="text-[var(--brand-accent)]" size={18} />
                  <span className="text-sm font-semibold tracking-[-0.01em]">{label}</span>
                  <span className="text-xs leading-5 text-[var(--brand-ink-dim)]">
                    {desktopOnly ? DECISION_DESKTOP_ONLY : hint}
                  </span>
                </button>
              </li>
              )
            })}
          </ul>
        </section>

        {shouldShowImportSection(unclaimed, imported.length > 0) && (
          <section aria-labelledby="import-heading" className={`p-5 sm:p-7 ${GLASS_PANEL}`}>
            <div className="space-y-2">
              <Eyebrow>Found on this server</Eyebrow>
              <h2 className="text-xl font-semibold tracking-[-0.02em] sm:text-2xl" id="import-heading">
                Import local projects
              </h2>
              <p className="max-w-[70ch] text-sm leading-6 text-[var(--brand-ink-dim)]">
                These projects were saved before multi-user accounts existed, so they do not belong
                to any workspace yet. Importing one moves it — and its scenarios — into yours.
              </p>
            </div>

            <div aria-live="polite">
              {imported.map(([name, result]) => (
                <div
                  className="mt-4 rounded-[13px] border border-[color-mix(in_srgb,var(--brand-accent)_45%,transparent)] bg-[color-mix(in_srgb,var(--brand-ink)_6%,transparent)] px-4 py-3 text-sm leading-6 text-[var(--brand-accent-soft)]"
                  key={name}
                >
                  <p>{result.message}</p>
                  {result.warnings.length > 0 && (
                    <ul className="mt-2 list-disc space-y-1 pl-5 text-xs text-[var(--brand-warn)]">
                      {result.warnings.map(warning => (
                        <li key={warning}>{warning}</li>
                      ))}
                    </ul>
                  )}
                </div>
              ))}
            </div>

            {unclaimedRows.length === 0 && (
              <p className="mt-4 text-sm leading-6 text-[var(--brand-ink-dim)]">
                Nothing else is waiting to be imported on this server.
              </p>
            )}

            <ul className="mt-5 grid list-none gap-3 p-0 empty:hidden">
              {unclaimedRows.map((row: UnclaimedProject) => {
                const isPending = importing.includes(row.name)
                const failure = feedback[row.name]?.tone === 'error' ? feedback[row.name] : null
                const scenarioLabel = scenarioCountLabel(row.descendant_names.length)
                // `resolveScenType`, not the legacy-only decoder: the
                // category is a real field now, and reading the description
                // in isolation made this page disagree with the scenario
                // panel about the same project whenever both channels were
                // populated. One row must not have two texts.
                const scenarioText = resolveScenType(row).text
                return (
                  <li
                    className="rounded-[18px] border border-[var(--brand-line)] bg-[color-mix(in_srgb,var(--brand-surface)_66%,transparent)] p-4"
                    key={row.name}
                  >
                    <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
                      <div className="min-w-0 space-y-2">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="break-words text-base font-semibold tracking-[-0.01em]">
                            {row.name}
                          </span>
                          {scenarioLabel && <Badge tone="mint">{scenarioLabel}</Badge>}
                          {row.parent_project && (
                            <Badge>Scenario of {row.parent_project}</Badge>
                          )}
                          {!row.has_network && (
                            <Badge
                              title="No network file was found in this project folder."
                              tone="warn"
                            >
                              <span aria-hidden="true">⚠</span> No network file
                            </Badge>
                          )}
                        </div>
                        {scenarioText && (
                          <p className="text-sm leading-6 text-[var(--brand-ink-dim)]">{scenarioText}</p>
                        )}
                        {!row.has_network && (
                          <p className="text-xs leading-5 text-[var(--brand-warn)]">
                            Only metadata was found on disk — this project will import without a
                            network and open empty.
                          </p>
                        )}
                      </div>
                      <button
                        className={`${PRIMARY_BUTTON} w-full sm:w-auto`}
                        disabled={isPending}
                        onClick={() => importProject.mutate(row.name)}
                        type="button"
                      >
                        {isPending ? 'Importing…' : 'Import'}
                      </button>
                    </div>

                    {failure && (
                      <p
                        className="mt-3 rounded-[13px] border border-[var(--brand-error-line)] bg-[var(--brand-error-bg)] px-3 py-2.5 text-sm leading-6 text-[var(--brand-danger)]"
                        role="alert"
                      >
                        {failure.message}
                      </p>
                    )}
                  </li>
                )
              })}
            </ul>
          </section>
        )}
      </div>

      {launching && (
        <div
          aria-live="polite"
          className="pypsa-fade-in fixed inset-0 z-50 grid place-items-center bg-[color-mix(in_srgb,var(--brand-bg)_74%,transparent)] backdrop-blur-[6px]"
          role="status"
        >
          <div className="flex flex-col items-center gap-4 px-6 text-center">
            <span
              aria-hidden="true"
              className="h-9 w-9 rounded-full border-2 border-[color-mix(in_srgb,var(--brand-accent)_25%,transparent)] border-t-[var(--brand-accent)] motion-safe:animate-spin"
            />
            <span className="text-[11px] uppercase tracking-[0.18em] text-[var(--brand-ink-dim)]">Opening</span>
            <span className="max-w-[24ch] break-words text-2xl font-semibold tracking-[-0.02em]">
              {launching.name}
            </span>
          </div>
        </div>
      )}

      <DeleteProjectDialog project={deleting} onClose={() => setDeleting(null)} />
      <WorkbookImportHost />
      <ModelImportHost />

      {wizardTab && (
        <NewProjectWizard
          existingProjects={projects}
          initialTab={wizardTab}
          initialCloneSource={wizardTab === 'clone' ? duplicateOf : undefined}
          isPending={createBlank.isPending}
          onClose={closeWizard}
          onConfirm={(name, overwrite) => createBlank.mutate({ name, overwrite })}
          onDecisionStart={() => navigate('/app')}
        />
      )}
    </div>

      <AssistantDock />
    </div>
  )
}
