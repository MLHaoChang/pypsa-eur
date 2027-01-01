// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import toast from 'react-hot-toast'
import { MemoryRouter, useLocation } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import client from '../../../api/client'
import { networkApi } from '../../../api/network'
import { projectsApi } from '../../../api/projects'
import type { ProjectInfo } from '../../../api/types'
import { getPostLoginPath } from '../../../auth/resume'
import { useDesignGoalStore } from '../../../store/designGoalStore'
import { useUIStore } from '../../../store/uiStore'
import * as projectActions from '../../../utils/projectActions'
import { ProjectsPage } from './ProjectsPage'

const mode = vi.hoisted(() => ({ authEnabled: false }))
vi.mock('../../../auth/AuthModeProvider', () => ({ useAuthMode: () => mode }))
vi.mock('../../../layout/NewProjectWizard', () => ({
  default: ({ fixedCloneProject }: { fixedCloneProject: ProjectInfo }) => (
    <div role="dialog" aria-label="Example copy form">{fixedCloneProject.id}</div>
  ),
}))

function project(name: string, settings: Partial<ProjectInfo> = {}): ProjectInfo {
  return { id: name, name, created_at: '2026-02-05T10:00:00Z', has_solver_config: false,
    bus_count: 0, snapshot_count: 0, objective: null, ...settings }
}

function Location() {
  const { pathname, search } = useLocation()
  return <output aria-label="Example location">{pathname + search}</output>
}

function show(props: Partial<Parameters<typeof ProjectsPage>[0]> = {}, seed?: ProjectInfo[]) {
  const query = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  if (seed) query.setQueryData(['projects'], seed)
  const onNew = vi.fn()
  const result = render(
    <MemoryRouter><QueryClientProvider client={query}>
      <ProjectsPage onNew={onNew} {...props} />
      <Location />
    </QueryClientProvider></MemoryRouter>,
  )
  return { ...result, onNew, query }
}

const list = () => vi.mocked(projectsApi.list)
beforeEach(() => {
  vi.spyOn(projectsApi, 'list').mockResolvedValue([])
  vi.spyOn(projectsApi, 'listUnclaimed').mockResolvedValue([])
  vi.spyOn(networkApi, 'resetNetwork').mockResolvedValue(undefined as never)
  useUIStore.setState({ lastProjectId: null, currentProject: null })
  mode.authEnabled = false
})
afterEach(() => {
  useDesignGoalStore.setState({ edits: {} })
  vi.restoreAllMocks()
})

async function openProjectAction(name: string, action: 'Delete' | 'Rename') {
  const user = userEvent.setup()
  await user.click(screen.getByRole('button', { name }))
  await user.click(screen.getByRole('menuitem', { name: action }))
}

function sharedGoalDraft() {
  const name = 'Example shared goal'
  const selected = project(name, { id: 'selected', owner_email: 'editor@invalid.test' })
  const other = project(name, { id: 'other', owner_email: 'viewer@invalid.test', my_access: 'view' })
  const edits = { [name]: { minimise: 'total_cost' } }
  useDesignGoalStore.setState({ edits })
  useUIStore.setState({ currentProject: name, lastProjectId: 'other' })
  return { selected, other, edits }
}

describe('ProjectsPage', () => {
  it('renders one heading and offers the first new project in an empty workspace', async () => {
    const user = userEvent.setup()
    const { onNew } = show()
    expect(screen.getAllByRole('heading', { level: 1 }).map(h => h.textContent)).toEqual(['Your projects'])
    await screen.findByText(/no projects yet/i)
    await user.click(screen.getByRole('button', { name: 'New project' }))
    expect(onNew).toHaveBeenCalledOnce()
  })

  it('distinguishes loading and a failed list from an empty workspace, and retries', async () => {
    let reject!: (reason: Error) => void
    list().mockReturnValueOnce(new Promise((_resolve, fail) => { reject = fail }))
      .mockResolvedValueOnce([project('Example recovered')])
    const user = userEvent.setup()
    show()
    expect(screen.getByText(/loading your projects/i)).toBeTruthy()
    reject(new Error('Example read failed'))
    const retry = await screen.findByRole('button', { name: /try again/i })
    expect(screen.queryByText(/no projects yet/i)).toBeNull()
    await user.click(retry)
    expect(await screen.findByRole('link', { name: 'Open Example recovered' })).toBeTruthy()
    expect(list()).toHaveBeenCalledTimes(2)
  })

  it('uses a real, encoded link for the last open project and supports keyboard activation', async () => {
    const user = userEvent.setup()
    useUIStore.setState({ lastProjectId: 'old/uuid' })
    list().mockResolvedValue([
      project('Example new', { created_at: '2026-02-07' }),
      project('Example open', { id: 'old/uuid' }),
    ])
    show()
    await screen.findByRole('link', { name: 'Open Example open' })
    const first = screen.getAllByRole('listitem')[0]
    const link = within(first).getByRole('link', { name: 'Open Example open' })
    expect(link.getAttribute('href')).toBe(getPostLoginPath('old/uuid'))
    link.focus()
    await user.keyboard('{Enter}')
    expect(screen.getByLabelText('Example location').textContent).toBe(getPostLoginPath('old/uuid'))
  })

  it('keeps names as text, scopes scenario counts by owner, and leaves viewers without a menu', async () => {
    list().mockResolvedValue([
      project('Example <img src=fake onerror=alert(1)>', { id: 'first', owner_email: 'example-a@invalid.test' }),
      project('Example <img src=fake onerror=alert(1)>', { id: 'second', owner_email: 'example-b@invalid.test', my_access: 'view' }),
      project('Example child', { owner_email: 'example-a@invalid.test', parent_project: 'Example <img src=fake onerror=alert(1)>' }),
    ])
    const { container } = show()
    const first = (await screen.findByText('example-a@invalid.test')).closest('li')!
    const second = (await screen.findByText('example-b@invalid.test')).closest('li')!
    expect(container.querySelector('img[src="fake"]')).toBeNull()
    expect(screen.getAllByRole('listitem')).toHaveLength(2)
    expect(within(first).getByText(/1 scenario/i)).toBeTruthy()
    expect(within(second).queryByText(/scenario/i)).toBeNull()
    expect(within(second).getByText(/view only/i)).toBeTruthy()
    expect(within(second).queryByRole('button', { name: /more/i })).toBeNull()
    expect(within(first).getByRole('link').getAttribute('href')).not.toBe(within(second).getByRole('link').getAttribute('href'))
  })

  it('has no opening link for missing files and allows the editor to remove its entry', async () => {
    list().mockResolvedValue([project('Example missing', { missing: true })])
    const user = userEvent.setup()
    show()
    expect(await screen.findByText(/files missing/i)).toBeTruthy()
    expect(screen.queryByRole('link', { name: /Example missing/ })).toBeNull()
    await user.click(screen.getByRole('button', { name: /more for Example missing/i }))
    expect(screen.getAllByRole('menuitem').map(item => item.textContent)).toEqual(['Delete'])
  })

  it('uses the supplied status and omits an inferred verdict for a finished study', async () => {
    list().mockResolvedValue([
      project('Example finished', { study_finished: true, objective: 55, has_orphan_tmp: true }),
      project('Example supplied', { details_unreadable: true }),
    ])
    show({ cardOf: row => row.name === 'Example supplied' ? {
      kind: 'Example system', place: 'Example place', chip: { kind: 'outOfDate', word: 'Out of date' },
    } : undefined })
    expect(await screen.findByText(/interrupted save/i)).toBeTruthy()
    expect(screen.getByText(/details could not be read/i)).toBeTruthy()
    expect(screen.getByText(/Example place/)).toBeTruthy()
    expect(screen.getByText('Out of date')).toBeTruthy()
    expect(screen.queryByText(/goal reached/i)).toBeNull()
  })

  it('warns about a taken rename before making a request and restores focus after a save', async () => {
    const post = vi.spyOn(client, 'post').mockImplementation(async (_path, body) => {
      const name = (body as { new_name: string }).new_name
      list().mockResolvedValue([project(name, { id: 'source' }), project('Example taken')])
      return { data: project(name, { id: 'source' }) }
    })
    const user = userEvent.setup()
    list().mockResolvedValue([project('Example source', { id: 'source', owner_email: 'example-a@invalid.test' }),
      project('Example taken', { owner_email: 'example-b@invalid.test' })])
    show()
    await user.click(await screen.findByRole('button', { name: /more for Example source/i }))
    await user.click(screen.getByRole('menuitem', { name: 'Rename' }))
    const field = screen.getByRole('textbox', { name: /new name for Example source/i })
    await user.clear(field)
    await user.type(field, 'Example taken{Enter}')
    expect(screen.getByRole('alert').textContent).toMatch(/already exists/i)
    expect(post).not.toHaveBeenCalled()
    await user.clear(field)
    await user.type(field, 'Example new title{Enter}')
    expect(await screen.findByRole('link', { name: 'Open Example new title' })).toBeTruthy()
    await waitFor(() => expect(document.activeElement).toBe(screen.getByRole('button', { name: /more for Example new title/i })))
    expect(post).toHaveBeenCalledOnce()
  })

  it('asks before deletion, shows descendant names after refusal, and closes the open project', async () => {
    const original = project('Example original', { id: 'source' })
    const next = project('Example next')
    list().mockResolvedValue([original, next])
    useUIStore.setState({ currentProject: original.name })
    const remove = vi.spyOn(projectActions, 'deleteProjectStoppingItsRun')
      .mockRejectedValueOnce({ response: { status: 409, data: { detail: {
        error_kind: 'descendants_exist', descendants: ['Example child'],
      } } } })
      .mockImplementationOnce(async () => {
        list().mockResolvedValue([next])
        return { deleted: [original.name], failed: [] }
      })
    const user = userEvent.setup()
    show()
    await user.click(await screen.findByRole('button', { name: /more for Example original/i }))
    await user.click(screen.getByRole('menuitem', { name: 'Delete' }))
    expect(remove).not.toHaveBeenCalled()
    await user.click(screen.getByRole('button', { name: 'Delete' }))
    expect(await screen.findByText(/Example child/)).toBeTruthy()
    expect(remove.mock.calls).toEqual([['source', false, true]])
    await user.click(screen.getByRole('button', { name: 'Delete all' }))
    await waitFor(() => expect(useUIStore.getState().currentProject).toBeNull())
    expect(remove.mock.calls).toEqual([['source', false, true], ['source', true, true]])
    await waitFor(() => expect(document.activeElement).toBe(screen.getByRole('link', { name: 'Open Example next' })))
  })

  it.each([
    ['example-a@invalid.test', false, false, false, true],
    ['example-b@invalid.test', false, false, false, false],
    ['example-b@invalid.test', true, false, false, true],
    ['example-a@invalid.test', false, true, false, false],
    ['example-b@invalid.test', true, false, true, true],
    ['example-a@invalid.test', false, true, true, false],
  ])('reconciles cascade for owner %s, reparenting %s, replacement %s and legacy binding %s',
    async (activeOwner, reparented, replaced, legacy, closesActive) => {
    const root = project('Example selected', { id: 'selected', owner_email: 'example-a@invalid.test' })
    const active = project('Example active child', { id: 'active', owner_email: activeOwner,
      parent_project: replaced ? root.name : 'Example previous base' })
    list().mockResolvedValueOnce([root, active]).mockResolvedValue(
      [root, replaced ? { ...active, id: 'replacement' }
        : reparented ? { ...active, owner_email: root.owner_email, parent_project: root.name } : active],
    )
    useUIStore.setState({ currentProject: active.name, lastProjectId: legacy ? active.name : 'active' })
    const remove = vi.spyOn(projectActions, 'deleteProjectStoppingItsRun')
      .mockRejectedValueOnce({ response: { status: 409, data: { detail: {
        error_kind: 'descendants_exist', descendants: [active.name],
      } } } })
      .mockImplementationOnce(async () => {
        list().mockResolvedValue(closesActive ? [] : [active])
        return { deleted: [active.name, root.name], failed: [] }
      })
    const user = userEvent.setup()
    show()
    await user.click(await screen.findByRole('button', { name: /more for Example selected/i }))
    await user.click(screen.getByRole('menuitem', { name: 'Delete' }))
    await user.click(screen.getByRole('button', { name: 'Delete' }))
    await screen.findByRole('button', { name: 'Delete all' })
    expect(screen.getByRole('dialog').textContent?.includes('The open project will close')).toBe(closesActive)
    await user.click(screen.getByRole('button', { name: 'Delete all' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    expect(remove.mock.calls).toEqual([['selected', false, false], ['selected', true, closesActive]])
    expect(useUIStore.getState().currentProject).toBe(closesActive ? null : active.name)
    expect(networkApi.resetNetwork).toHaveBeenCalledTimes(Number(closesActive))
  })

  it('corroborates the old active ID if a same-name replacement opens while refresh is pending', async () => {
    const root = project('Example root', { id: 'root', owner_email: 'fixture@invalid.test' })
    const child = project('Example child', { id: 'old', owner_email: root.owner_email, parent_project: root.name })
    const replacement = { ...child, id: 'replacement', parent_project: null }
    let resolveRefresh!: (rows: ProjectInfo[]) => void
    list().mockReturnValueOnce(new Promise(resolve => { resolveRefresh = resolve })).mockResolvedValue([replacement])
    useUIStore.getState().setCurrentProject(child.name, child.id)
    const remove = vi.spyOn(projectActions, 'deleteProjectStoppingItsRun')
      .mockRejectedValueOnce({ response: { status: 409, data: { detail: {
        error_kind: 'descendants_exist', descendants: [child.name],
      } } } })
      .mockResolvedValueOnce({ deleted: [root.name], failed: [] })
    const user = userEvent.setup()
    show({}, [root, child])
    await user.click(screen.getByRole('button', { name: /more for Example root/i }))
    await user.click(screen.getByRole('menuitem', { name: 'Delete' }))
    await user.click(screen.getByRole('button', { name: 'Delete' }))
    await waitFor(() => expect(list()).toHaveBeenCalledOnce())
    await act(async () => {
      useUIStore.getState().setCurrentProject(replacement.name, replacement.id)
      resolveRefresh([root, replacement])
    })
    await user.click(await screen.findByRole('button', { name: 'Delete all' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    expect(remove.mock.calls).toEqual([['root', false, false], ['root', true, false]])
    expect(networkApi.resetNetwork).not.toHaveBeenCalled()
    expect(useUIStore.getState().lastProjectId).toBe(replacement.id)
  })

  it.each(['missing selected ID', 'renamed active ID', 'partial success', 'binding closes at confirmation', 'binding changes during reset'])(
    'uses the current binding after cascade: %s', async scenario => {
      const root = project('Example selected', { id: 'selected', owner_email: 'fixture@invalid.test' })
      const active = project('Example child', { id: 'active', owner_email: root.owner_email, parent_project: root.name })
      const next = project('Example other', { id: 'other' })
      const refreshed = [
        ...(scenario === 'missing selected ID' ? [] : [root]),
        scenario === 'renamed active ID' ? { ...active, name: 'Example renamed' } : active,
        next,
      ]
      list().mockResolvedValue(refreshed)
      useUIStore.setState({ currentProject: active.name, lastProjectId: active.id ?? null })
      const swaps = scenario === 'binding changes during reset'
      const closesBeforeConfirm = scenario === 'binding closes at confirmation'
      const corroborated = swaps || closesBeforeConfirm || scenario === 'partial success'
      if (swaps) vi.mocked(networkApi.resetNetwork).mockImplementationOnce(async () => {
        useUIStore.setState({ currentProject: next.name, lastProjectId: next.id ?? null })
        return undefined as never
      })
      const remove = vi.spyOn(projectActions, 'deleteProjectStoppingItsRun')
        .mockRejectedValueOnce({ response: { status: 409, data: { detail: {
          error_kind: 'descendants_exist', descendants: [active.name],
        } } } })
        .mockResolvedValueOnce(scenario === 'partial success'
          ? { deleted: [root.name], failed: [active.name] }
          : { deleted: [root.name, active.name], failed: [] })
      const user = userEvent.setup()
      show({}, [root, active, next])
      await user.click(await screen.findByRole('button', { name: /more for Example selected/i }))
      await user.click(screen.getByRole('menuitem', { name: 'Delete' }))
      await user.click(screen.getByRole('button', { name: 'Delete' }))
      const confirm = await screen.findByRole('button', { name: 'Delete all' })
      expect(Boolean(screen.queryByText(/The open project will close/))).toBe(corroborated)
      if (closesBeforeConfirm) {
        act(() => useUIStore.getState().setCurrentProject(null))
        expect(useUIStore.getState().lastProjectId).toBe(active.id)
      }
      await user.click(confirm)
      await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
      expect(remove.mock.calls).toEqual([['selected', false, false], ['selected', true, corroborated && !closesBeforeConfirm]])
      expect(networkApi.resetNetwork).toHaveBeenCalledTimes(Number(swaps))
      expect(useUIStore.getState().currentProject).toBe(closesBeforeConfirm ? null : swaps ? next.name : active.name)
    },
  )

  it.each([['wrong status', 422], ['failed refresh', 409]] as const)(
    'does not authorise a cascade on %s', async (reason, status) => {
      const root = project('Example selected', { id: 'selected' })
      const active = project('Example child', { id: 'active', parent_project: root.name })
      list().mockRejectedValueOnce(new Error('Refresh unavailable'))
      useUIStore.setState({ currentProject: active.name, lastProjectId: active.id ?? null })
      const remove = vi.spyOn(projectActions, 'deleteProjectStoppingItsRun')
        .mockRejectedValueOnce({ response: { status, data: { detail: {
          error_kind: 'descendants_exist', descendants: [active.name], message: 'Server refusal',
        } } } })
      const user = userEvent.setup()
      show({}, [root, active])
      await user.click(await screen.findByRole('button', { name: /more for Example selected/i }))
      await user.click(screen.getByRole('menuitem', { name: 'Delete' }))
      await user.click(screen.getByRole('button', { name: 'Delete' }))
      const dialog = within(await screen.findByRole('dialog'))
      expect((await dialog.findByRole('alert')).textContent).toContain(status === 422 ? 'Server refusal' : 'Refresh unavailable')
      expect(dialog.queryByRole('button', { name: 'Delete all' })).toBeNull()
      expect(list()).toHaveBeenCalledTimes(reason === 'wrong status' ? 0 : 1)
      expect(remove.mock.calls).toEqual([['selected', false, false]])
      expect(networkApi.resetNetwork).not.toHaveBeenCalled()
    },
  )

  it('asks for cascade confirmation without displaying a damaged list of child names', async () => {
    const root = project('Example selected', { id: 'selected' })
    const remove = vi.spyOn(projectActions, 'deleteProjectStoppingItsRun')
      .mockRejectedValueOnce({ response: { status: 409, data: { detail: {
        error_kind: 'descendants_exist', descendants: ['Example child', { name: 'Untrusted' }, 42, null],
      } } } })
      .mockRejectedValueOnce({ response: { status: 409, data: { detail: {
        error_kind: 'descendants_exist', descendants: ['Example child'], message: 'Cascade was refused',
      } } } })
    const user = userEvent.setup()
    show({}, [root])
    await user.click(await screen.findByRole('button', { name: /more for Example selected/i }))
    await user.click(screen.getByRole('menuitem', { name: 'Delete' }))
    await user.click(screen.getByRole('button', { name: 'Delete' }))
    const confirm = await screen.findByRole('button', { name: 'Delete all' })
    const dialog = within(screen.getByRole('dialog'))
    expect(dialog.getByText(/1 child scenario \(Example child\)/)).toBeTruthy()
    expect(dialog.queryByText(/Untrusted|42|object Object/)).toBeNull()
    await user.click(confirm)
    expect((await dialog.findByRole('alert')).textContent).toContain('Cascade was refused')
    expect(remove.mock.calls).toEqual([['selected', false, false], ['selected', true, false]])
    expect(networkApi.resetNetwork).not.toHaveBeenCalled()
  })

  it('does not reset a different owner’s open workspace when deleting the selected same-name row', async () => {
    list().mockResolvedValue([
      project('Example shared', { id: 'selected', owner_email: 'example-a@invalid.test' }),
      project('Example shared', { id: 'active', owner_email: 'example-b@invalid.test', my_access: 'view' }),
    ])
    useUIStore.setState({ currentProject: 'Example shared', lastProjectId: 'active' })
    const remove = vi.spyOn(projectActions, 'deleteProjectStoppingItsRun')
      .mockResolvedValue({ deleted: ['Example shared'], failed: [] })
    const user = userEvent.setup()
    show()
    await user.click(await screen.findByRole('button', { name: /more for Example shared/i }))
    await user.click(screen.getByRole('menuitem', { name: 'Delete' }))
    await user.click(screen.getByRole('button', { name: 'Delete' }))
    await waitFor(() => expect(remove.mock.calls).toEqual([['selected', false, false]]))
    expect(networkApi.resetNetwork).not.toHaveBeenCalled()
    expect(useUIStore.getState().currentProject).toBe('Example shared')
  })

  it('does not rename a different owner’s open workspace when renaming the selected same-name row', async () => {
    const selected = project('Example shared', { id: 'selected', owner_email: 'example-a@invalid.test' })
    const active = project('Example shared', { id: 'active', owner_email: 'example-b@invalid.test', my_access: 'view' })
    list().mockResolvedValue([selected, active])
    useUIStore.setState({ currentProject: active.name, lastProjectId: 'active' })
    const post = vi.spyOn(client, 'post').mockImplementation(async () => {
      const renamed = { ...selected, name: 'Example renamed' }
      list().mockResolvedValue([renamed, active])
      return { data: renamed }
    })
    const user = userEvent.setup()
    show()
    await user.click(await screen.findByRole('button', { name: /more for Example shared/i }))
    await user.click(screen.getByRole('menuitem', { name: 'Rename' }))
    const field = screen.getByRole('textbox', { name: /new name for Example shared/i })
    await user.clear(field)
    await user.type(field, 'Example renamed{Enter}')
    expect(await screen.findByRole('link', { name: 'Open Example renamed' })).toBeTruthy()
    expect(post.mock.calls[0][0]).toMatch(/selected\/rename$/)
    expect(useUIStore.getState().currentProject).toBe(active.name)
  })

  it('review regression: delete leaves the other owner’s same-name goal draft', async () => {
    const { selected, other, edits } = sharedGoalDraft()
    list().mockResolvedValue([other])
    const remove = vi.spyOn(projectActions, 'deleteProjectStoppingItsRun')
      .mockResolvedValue({ deleted: [selected.name], failed: [] })
    show({}, [selected, other])
    await openProjectAction('More for Example shared goal, editor@invalid.test', 'Delete')
    fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Delete' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    expect(remove.mock.calls).toEqual([['selected', false, false]])
    expect(useDesignGoalStore.getState().edits).toEqual(edits)
  })

  it('review regression: rename leaves the other owner’s same-name goal draft', async () => {
    const { selected, other, edits } = sharedGoalDraft()
    const renamed = { ...selected, name: 'Example goal renamed' }
    list().mockResolvedValue([renamed, other])
    const post = vi.spyOn(client, 'post').mockResolvedValue({ data: renamed })
    show({}, [selected, other])
    await openProjectAction('More for Example shared goal, editor@invalid.test', 'Rename')
    const input = screen.getByRole('textbox', { name: 'New name for Example shared goal' })
    fireEvent.change(input, { target: { value: renamed.name } })
    fireEvent.submit(input.closest('form')!)
    expect(await screen.findByRole('link', { name: 'Open Example goal renamed' })).toBeTruthy()
    expect(post.mock.calls[0][0]).toMatch(/selected\/rename$/)
    expect(useDesignGoalStore.getState().edits).toEqual(edits)
  })

  it('review regression: names the children left after a partial cascade', async () => {
    const root = project('Example root')
    const failed = ['Example first child', 'Example second child']
    const notify = vi.spyOn(toast, 'error').mockImplementation(() => '')
    vi.spyOn(projectActions, 'deleteProjectStoppingItsRun')
      .mockRejectedValueOnce({ response: { status: 409, data: { detail: {
        error_kind: 'descendants_exist', descendants: failed,
      } } } })
      .mockResolvedValueOnce({ deleted: [root.name], failed })
    show({}, [root])
    await openProjectAction('More for Example root', 'Delete')
    fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Delete' }))
    fireEvent.click(await screen.findByRole('button', { name: 'Delete all' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    expect(notify).toHaveBeenCalledExactlyOnceWith('Could not delete Example first child, Example second child.')
  })

  it('review regression: refetches the list after a successful delete', async () => {
    const deleted = project('Example removed')
    const remaining = project('Example remaining')
    list().mockResolvedValue([remaining])
    vi.spyOn(projectActions, 'deleteProjectStoppingItsRun')
      .mockResolvedValue({ deleted: [deleted.name], failed: [] })
    show({}, [deleted, remaining])
    await openProjectAction('More for Example removed', 'Delete')
    expect(list()).not.toHaveBeenCalled()
    fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Delete' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    expect(list()).toHaveBeenCalledOnce()
    await waitFor(() => expect(screen.queryByRole('link', { name: 'Open Example removed' })).toBeNull())
    expect(screen.getByRole('link', { name: 'Open Example remaining' })).toBeTruthy()
  })

  it('review regression: sends one delete for two confirmations before a reply', async () => {
    const row = project('Example pending', { id: 'pending' })
    let resolveDelete!: (result: { deleted: string[]; failed: string[] }) => void
    const reply = new Promise<Parameters<typeof resolveDelete>[0]>(resolve => { resolveDelete = resolve })
    const remove = vi.spyOn(projectActions, 'deleteProjectStoppingItsRun').mockReturnValue(reply)
    show({}, [row])
    await openProjectAction('More for Example pending', 'Delete')
    const button = within(screen.getByRole('dialog')).getByRole('button', { name: 'Delete' })
    // Both events arrive before React renders the disabled pending button.
    await act(async () => { button.click(); button.click() })
    const calls = remove.mock.calls.slice()
    await act(async () => resolveDelete({ deleted: [row.name], failed: [] }))
    expect(calls).toEqual([['pending', false, false]])
  })

  it('hands Copy the selected project identity and uses the shared download action', async () => {
    list().mockResolvedValue([project('Example source', { id: 'source-id' })])
    const download = vi.spyOn(projectActions, 'downloadProjectBundle').mockResolvedValue('download')
    const user = userEvent.setup()
    show()
    const opener = await screen.findByRole('button', { name: /more for Example source/i })
    await user.click(opener)
    await user.click(screen.getByRole('menuitem', { name: 'Download' }))
    expect(download.mock.calls[0][0]).toBe('source-id')
    await user.click(opener)
    await user.click(screen.getByRole('menuitem', { name: 'Copy' }))
    expect((await screen.findByRole('dialog', { name: 'Example copy form' })).textContent).toBe('source-id')
  })

  it('folds stroke letters and sharp s and unifies overlapping highlighted ranges', async () => {
    list().mockResolvedValue([
      project('Example Øresu\u0301nd Łódź Straße'),
      ...Array.from({ length: 9 }, (_, index) => project('Example project ' + index)),
    ])
    show()
    await screen.findByRole('link', { name: /Open Example Øres/ })
    const input = screen.getByRole('searchbox', { name: /search projects/i })
    fireEvent.change(input, { target: { value: 'oresund lodz strass rasse' } })
    expect(screen.getAllByRole('listitem')).toHaveLength(1)
    const card = screen.getByRole('listitem')
    expect(within(card).getByRole('link').textContent).toContain('Example Øresu\u0301nd Łódź Straße')
    expect([...card.querySelectorAll('mark')].map(mark => mark.textContent)).toEqual(['Øresu\u0301nd', 'Łódź', 'Straße'])
  })

  it('draws 200 cards in one list within the allowed local timing bound', () => {
    const examples = Array.from({ length: 200 }, (_, i) => project('Example ' + i))
    const beginning = performance.now()
    const { container } = show({}, examples)
    expect(performance.now() - beginning).toBeLessThan(2_000)
    expect(container.querySelectorAll('ul > li')).toHaveLength(200)
  })

  it('shows web claims only where present and calls the optional desktop folder entry', async () => {
    const folder = vi.fn()
    mode.authEnabled = true
    vi.mocked(projectsApi.listUnclaimed).mockResolvedValue([{
      name: 'Example legacy', parent_project: null, scenario_description: null,
      scenario_type: null, has_network: true, descendant_names: [],
    }])
    const user = userEvent.setup()
    show({ onFolder: folder })
    await user.click(await screen.findByRole('button', { name: /older projects/i }))
    expect(screen.getByText('Example legacy')).toBeTruthy()
    await user.click(screen.getByRole('button', { name: /folder on this computer/i }))
    await user.click(screen.getByRole('button', { name: 'Open folder' }))
    expect(folder).toHaveBeenCalledOnce()
  })
})
