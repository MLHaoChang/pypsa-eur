// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { lazy, Suspense, useEffect, useId, useMemo, useRef, useState } from 'react'
import { formatApiDetail } from '../../../api/client'
import { projectsApi } from '../../../api/projects'
import type { ProjectInfo } from '../../../api/types'
import { useAuthMode } from '../../../auth/AuthModeProvider'
import { useUIStore } from '../../../store/uiStore'
import { projectsText as words } from '../../../texts/pages/startProjects'
import { Button, MainButton } from '../../../ui/Button'
import { ClosedRow } from '../../../ui/ClosedRow'
import { Heading } from '../../../ui/Heading'
import type { PictureProps } from '../../../ui/contracts'
import { Empty } from '../../../ui/states/Empty'
import { Loading } from '../../../ui/states/Loading'
import { downloadProjectBundle } from '../../../utils/projectActions'
import { isRootProject, sortUnclaimedRows } from '../../projectsHome'
import { RemoveProject } from './ProjectEdits'
import { ProjectCard, type CardDetails } from './ProjectCard'
import { cardKey, projectCards } from './projectCards'

const NewProjectWizard = lazy(() => import('../../../layout/NewProjectWizard'))
const PROJECTS = ['projects'] as const
const UNCLAIMED = ['projects', 'unclaimed'] as const
const NONE: readonly ProjectInfo[] = []

interface ProjectsPageProps {
  onNew: () => void
  cardOf?: (project: ProjectInfo) => CardDetails | undefined
  pictureOf?: (project: ProjectInfo) => PictureProps | undefined
  onFolder?: () => void
}

interface FocusRequest {
  primary: string
  alternate?: string
  menu: boolean
}

export function ProjectsPage({ onNew, cardOf, pictureOf, onFolder }: ProjectsPageProps) {
  const heading = useId()
  const { authEnabled } = useAuthMode()
  const queryClient = useQueryClient()
  const recent = useUIStore(state => state.lastProjectId)
  const listing = useQuery({ queryKey: PROJECTS, queryFn: projectsApi.list, staleTime: 10_000 })
  const oldProjects = useQuery({ queryKey: UNCLAIMED, queryFn: projectsApi.listUnclaimed,
    enabled: authEnabled, staleTime: 10_000, retry: false })
  const projects = listing.data ?? NONE
  const hasSearch = projects.filter(isRootProject).length >= 10
  const [term, setTerm] = useState('')
  const query = hasSearch ? term : ''
  const rows = useMemo(() => projectCards(projects, query, recent), [projects, query, recent])
  const duplicateNames = useMemo(() => {
    const seen = new Set<string>()
    const repeated = new Set<string>()
    for (const { name } of projects.filter(isRootProject)) {
      if (seen.has(name)) repeated.add(name)
      seen.add(name)
    }
    return repeated
  }, [projects])
  const unclaimed = useMemo(() => authEnabled ? sortUnclaimedRows(oldProjects.data ?? []) : [],
    [authEnabled, oldProjects.data])
  const [showOld, setShowOld] = useState(false)
  const [showFolder, setShowFolder] = useState(false)
  const [renaming, setRenaming] = useState<string>()
  const [deleting, setDeleting] = useState<ProjectInfo | null>(null)
  const [copy, setCopy] = useState<ProjectInfo | null>(null)
  const [downloads, setDownloads] = useState<Record<string, string>>({})
  const [focus, setFocus] = useState<FocusRequest>()
  const wrapper = useRef<HTMLElement>(null)
  const cards = useRef(new Map<string, HTMLLIElement>())
  const [claimResult, setClaimResult] = useState<{ error?: string; notice?: string; warnings?: string[] }>()
  const claim = useMutation({
    mutationFn: projectsApi.importUnclaimed,
    onMutate: () => setClaimResult(undefined),
    onSuccess: async result => {
      setClaimResult({ notice: words.claimed(result.root.name), warnings: result.warnings })
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: PROJECTS }),
        queryClient.invalidateQueries({ queryKey: UNCLAIMED }),
      ])
    },
    onError: (error, name) => {
      const detail = (error as { response?: { data?: { detail?: unknown } } }).response?.data?.detail
      setClaimResult({ error: formatApiDetail(detail, words.claimFailed(name)) })
    },
  })

  useEffect(() => {
    if (!focus || deleting || renaming || copy) return
    const preferred = cards.current.get(focus.primary)
    const alternate = focus.alternate ? cards.current.get(focus.alternate) : undefined
    const target = (preferred || alternate)?.querySelector<HTMLElement>(
      preferred && focus.menu ? '[data-project-more]' : '[data-project-open], [data-project-more]',
    )
    const destination = target ?? wrapper.current?.querySelector<HTMLElement>('[data-main-button]')
    destination?.focus()
    if (queryClient.getQueryState(PROJECTS)?.fetchStatus !== 'fetching') setFocus(undefined)
  }, [copy, deleting, focus, listing.fetchStatus, queryClient, renaming, rows])

  function finishDelete() {
    if (!deleting) return
    const key = cardKey(deleting)
    const index = rows.findIndex(row => cardKey(row.project) === key)
    const alternate = rows[index + 1] ?? rows[index - 1]
    setFocus({ primary: key, alternate: alternate && cardKey(alternate.project), menu: true })
    setDeleting(null)
  }

  function closeCopy() {
    if (copy) setFocus({ primary: cardKey(copy), menu: true })
    setCopy(null)
    void queryClient.invalidateQueries({ queryKey: PROJECTS })
  }

  async function download(project: ProjectInfo) {
    const key = cardKey(project)
    setDownloads(current => ({ ...current, [key]: '' }))
    try {
      await downloadProjectBundle(project.id ?? project.name, { skipErrorToast: true })
    } catch {
      setDownloads(current => ({ ...current, [key]: words.downloadFailed }))
    }
  }

  return (
    <section ref={wrapper} aria-labelledby={heading} className="mx-auto grid max-w-7xl gap-ui-card p-ui-card">
      <Heading level={1} id={heading} text={words.title}
        aside={<span className="hidden md:inline-flex"><MainButton label={words.newProject} onClick={onNew} /></span>} />
      {hasSearch && (
        <label className="flex max-w-ui-input flex-col gap-ui-tag-y text-ui-small text-text">
          {words.search}
          <input type="search" value={term} onChange={event => setTerm(event.currentTarget.value)}
            className="ui-focus min-h-ui-control rounded-ui border border-control bg-bg px-ui-field-x text-ui" />
        </label>
      )}
      {listing.isError && <Loading state="unreadable" what={words.title} onRetry={() => { void listing.refetch() }} />}
      {listing.isLoading && <Loading state="loading" shape="cards" what={words.title} />}
      {!listing.isLoading && !listing.isError && !rows.length && (
        <Empty text={query.trim() ? words.noMatch : words.empty} />
      )}
      {rows.length > 0 && (
        <ul className="grid list-none gap-ui-card p-0 sm:grid-cols-2 lg:grid-cols-3">
          {rows.map(row => {
            const { project } = row
            const key = cardKey(project)
            return (
              <li key={key} ref={element => {
                if (element) cards.current.set(key, element)
                else cards.current.delete(key)
              }}>
                <ProjectCard row={row} details={cardOf?.(project)} picture={pictureOf?.(project)}
                  ownerLabel={duplicateNames.has(project.name) || project.my_access === 'view' ? project.owner_email ?? undefined : undefined}
                  renaming={renaming === key} projects={projects} downloadError={downloads[key]}
                  onDoneRenaming={name => {
                    setRenaming(undefined)
                    setFocus({ primary: key, alternate: name && cardKey({ ...project, name }), menu: true })
                  }}
                  onAction={action => {
                    if (action === 'rename') setRenaming(key)
                    else if (action === 'delete') setDeleting(project)
                    else if (action === 'duplicate') setCopy(project)
                    else void download(project)
                  }}
                />
              </li>
            )
          })}
        </ul>
      )}
      {!!unclaimed.length && (
        <ClosedRow title={words.older} summary={words.olderCount(unclaimed.length)} open={showOld}
          onToggle={() => setShowOld(open => !open)}>
          <ul className="grid gap-ui-tag-y">
            {unclaimed.map(row => <li key={row.name} className="flex flex-wrap items-center justify-between gap-ui-tag-y">
              <span>{row.name}</span>
              <Button label={words.claimLabel(row.name)} disabled={claim.isPending ? words.claiming : undefined}
                onClick={() => claim.mutate(row.name)} />
            </li>)}
          </ul>
        </ClosedRow>
      )}
      {claimResult?.error && <p role="alert" className="text-ui text-failed">{claimResult.error}</p>}
      {claimResult?.notice && <div role="status" className="text-ui">
        <p>{claimResult.notice}</p>
        {!!claimResult.warnings?.length && <ul>{claimResult.warnings.map((warning, i) => <li key={i}>{warning}</li>)}</ul>}
      </div>}
      {onFolder && (
        <ClosedRow title={words.localFolder} open={showFolder} onToggle={() => setShowFolder(open => !open)}>
          <Button label={words.openFolder} onClick={onFolder} />
        </ClosedRow>
      )}
      {deleting && <RemoveProject project={deleting} projects={projects} onClose={finishDelete} />}
      {copy && (
        <Suspense fallback={<Loading state="loading" shape="form" what={words.copy} />}>
          <NewProjectWizard existingProjects={[...projects]} initialTab="clone" initialCloneSource={copy.id ?? copy.name}
            isPending={false} onClose={closeCopy} onConfirm={() => { closeCopy(); onNew() }} />
        </Suspense>
      )}
    </section>
  )
}
