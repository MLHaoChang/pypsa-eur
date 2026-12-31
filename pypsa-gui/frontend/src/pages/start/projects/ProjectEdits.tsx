// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useEffect, useId, useRef, useState } from 'react'
import toast from 'react-hot-toast'
import client, { formatApiDetail } from '../../../api/client'
import { networkApi } from '../../../api/network'
import type { ProjectInfo } from '../../../api/types'
import { ConfirmDialog } from '../../../components/ConfirmDialog'
import { useDesignGoalStore } from '../../../store/designGoalStore'
import { useUIStore } from '../../../store/uiStore'
import { projectsText as words } from '../../../texts/pages/startProjects'
import { deleteProjectStoppingItsRun, invalidateNetworkQueries } from '../../../utils/projectActions'
import { canChange, renameRefusal } from '../../projectsHome/ProjectCardMenu'
import { describeDescendants, isDescendantsRefusal } from '../../ScenariosPanel'
import { cardKey, ownerKey, takenName } from './projectCards'

function activeProject(projects: readonly ProjectInfo[]) {
  const { currentProject, lastProjectId } = useUIStore.getState()
  if (!currentProject) return undefined
  const matching = projects.filter(project => project.name === currentProject)
  return matching.find(project => project.id && project.id === lastProjectId)
    ?? (matching.length === 1 && (!lastProjectId || lastProjectId === currentProject || !matching[0].id)
      ? matching[0] : undefined)
}

type CascadeScope = { text: string; descendants?: readonly string[] }

function takesActive(project: ProjectInfo, active: ProjectInfo, projects: readonly ProjectInfo[], scope?: CascadeScope) {
  if (cardKey(project) === cardKey(active)) return true
  const owner = ownerKey(project)
  if (!scope || owner !== ownerKey(active)) return false
  if (scope.descendants && !scope.descendants.includes(active.name)) return false
  // The server knows the current descendant graph but sends names only.
  // Use the tree-root owner and the stable active ID to corroborate a stale edge.
  if (scope.descendants && owner && active.id && active.id === useUIStore.getState().lastProjectId) {
    return true
  }
  const seen = new Set<string>()
  let parent = active.parent_project
  while (parent && !seen.has(parent)) {
    const candidates = projects.filter(row => ownerKey(row) === ownerKey(active) && row.name === parent)
    if (candidates.length !== 1) return false
    if (cardKey(candidates[0]) === cardKey(project)) return true
    seen.add(parent)
    parent = candidates[0].parent_project
  }
  return false
}

function apiError(error: unknown, fallback: string) {
  const e = error as { response?: { data?: { detail?: unknown } }; message?: string }
  return formatApiDetail(e.response?.data?.detail, e.message || fallback)
}

export function RenameProject({ project, projects, onDone }: {
  project: ProjectInfo; projects: readonly ProjectInfo[]; onDone: (name?: string) => void
}) {
  const qc = useQueryClient()
  const [name, setName] = useState(project.name)
  const [error, setError] = useState<string>()
  const pending = useRef(false)
  const input = useRef<HTMLInputElement>(null)
  const errorId = useId()
  useEffect(() => { input.current?.focus(); input.current?.select() }, [])
  const rename = useMutation({
    mutationFn: (name: string) => client.post<ProjectInfo>(
      `/projects/${encodeURIComponent(project.id ?? project.name)}/rename`,
      { new_name: name }, { skipErrorToast: true },
    ).then(response => response.data),
    onSuccess: (_result, name) => {
      const active = activeProject(projects)
      if (active && cardKey(active) === cardKey(project)) useUIStore.getState().renameProject(project.name, name)
      else if (!projects.some(other => cardKey(other) !== cardKey(project) && other.name === project.name)) {
        useDesignGoalStore.getState().rename(project.name, name)
      }
      void qc.invalidateQueries({ queryKey: ['projects'] })
      void qc.invalidateQueries({ queryKey: ['changelog'] })
      onDone(name)
    },
    onError: (error, wanted) => setError(renameRefusal(apiError(error, words.renameFailed), wanted)),
    onSettled: () => { pending.current = false },
  })

  function submit() {
    const wanted = name.trim()
    if (pending.current || !canChange(project)) return
    if (!wanted) { setError(words.nameNeeded); return }
    if (wanted === project.name) { onDone(); return }
    if (takenName(project, projects, wanted)) {
      setError(renameRefusal('already exists', wanted))
      return
    }
    pending.current = true
    rename.mutate(wanted)
  }

  return (
    <form className="relative z-10 grid gap-ui-tag-y" onSubmit={event => { event.preventDefault(); submit() }}>
      <input ref={input} aria-label={words.renameLabel(project.name)} aria-invalid={!!error}
        aria-describedby={error ? errorId : undefined} value={name} readOnly={rename.isPending}
        className={`ui-focus min-h-ui-control w-full rounded-ui border bg-bg px-ui-field-x text-ui
          ${error ? 'border-failed' : 'border-control'}`}
        onChange={event => { setName(event.currentTarget.value); setError(undefined) }}
        onKeyDown={event => {
          if (event.key === 'Escape' && !pending.current) { event.stopPropagation(); onDone() }
        }} />
      {error && <p role="alert" id={errorId} className="text-ui-small text-failed">{error}</p>}
      <button type="submit" disabled={rename.isPending}
        className="ui-focus min-h-ui-control justify-self-start rounded-ui border border-control px-ui-field-x text-ui-small">
        {words.saveName}
      </button>
    </form>
  )
}

export function RemoveProject({ project, projects, onClose }: {
  project: ProjectInfo; projects: readonly ProjectInfo[]; onClose: () => void
}) {
  const qc = useQueryClient()
  const [scope, setScope] = useState<CascadeScope>()
  const [error, setError] = useState<string>()
  const pending = useRef(false)
  const cascade = scope !== undefined
  const active = activeProject(projects)
  const closesActive = !!active && takesActive(project, active, projects, scope)
  const remove = useMutation({
    mutationFn: (withChildren: boolean) => {
      const now = activeProject(projects)
      return deleteProjectStoppingItsRun(project.id ?? project.name, withChildren,
        !!now && takesActive(project, now, projects, withChildren ? scope : undefined))
    },
    onSuccess: async ({ deleted, failed }, withChildren) => {
      void qc.invalidateQueries({ queryKey: ['projects'] })
      const open = activeProject(projects)
      if (open && deleted.includes(open.name) && takesActive(project, open, projects, withChildren ? scope : undefined)) {
        try { await networkApi.resetNetwork() } catch { /* Clear the binding even if the network was already removed. */ }
        const current = activeProject(projects)
        if (current && cardKey(current) === cardKey(open)) {
          const store = useUIStore.getState()
          store.setCurrentProject(null)
          store.setProjectName(words.untitled)
          invalidateNetworkQueries(qc, open.name)
        }
      }
      const obsolete = deleted.filter(name => !projects.some(other =>
        other.name === name && ownerKey(other) !== ownerKey(project)))
      useDesignGoalStore.getState().drop(obsolete)
      for (const name of obsolete) qc.removeQueries({ queryKey: ['compare-state', name] })
      if (failed.length) toast.error(words.deletePartial(failed))
      onClose()
    },
    onError: (failure, withChildren) => {
      const response = (failure as { response?: { status?: number; data?: { detail?: unknown } } }).response
      if (!withChildren && response?.status === 409 && isDescendantsRefusal(response.data?.detail)) {
        const detail = response.data?.detail as { descendants?: unknown }
        const descendants = Array.isArray(detail.descendants)
          ? detail.descendants.filter((name): name is string => typeof name === 'string') : undefined
        setScope({ text: describeDescendants(detail, project.name), descendants })
      } else {
        setError(apiError(failure, words.deleteFailed))
      }
    },
    onSettled: () => { pending.current = false },
  })
  return <ConfirmDialog open title={cascade ? words.deleteChildrenTitle : words.deleteTitle} danger
    confirmLabel={cascade ? words.deleteAll : words.delete} pending={remove.isPending}
    message={<>
      <p>{scope?.text ?? (project.missing ? words.removeMissing(project.name) : words.confirmDelete(project.name))}</p>
      {closesActive && <p>{words.closesOpen}</p>}
      {error && <p role="alert">{error}</p>}
    </>}
    onCancel={onClose} onConfirm={() => {
      if (pending.current || !canChange(project)) return
      pending.current = true
      setError(undefined)
      remove.mutate(cascade)
    }} />
}
