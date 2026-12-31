// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
// The words and the calls of the Save itself: layout/AppHeader.save.test.tsx.
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, cleanup, renderHook, waitFor } from '@testing-library/react'
import type { ReactNode } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { networkApi } from '../api/network'
import { useUIStore } from '../store/uiStore'
import { WRITABLE } from '../utils/lockState'
import { useSaveActivity, type SaveRefusal } from '../utils/saveProject'
import { saveStateOf, useSave, type SaveFacts } from './useSave'

const facts = (over: Partial<SaveFacts> = {}): SaveFacts => ({
  project: 'demo', readOnly: 'writable', otherProject: false, unsaved: false, saving: false, refusal: null, autosave: true, ...over,
})
const LOCKED: SaveRefusal = { kind: 'refused', sentence: 'Ada is editing.' }

describe('saveStateOf', () => {
  it.each<[string, Partial<SaveFacts>, unknown]>([
    ['saved', {}, { state: 'saved' }],
    ['unsaved', { unsaved: true }, { state: 'unsaved' }],
    ['saving', { unsaved: true, saving: true, refusal: LOCKED }, { state: 'saving' }],
    ['a refusal in the words of the server', { unsaved: true, refusal: LOCKED }, { state: 'refused', sentence: 'Ada is editing.' }],
    ['a refusal without words', { unsaved: true, refusal: { kind: 'failed', sentence: '' } }, { state: 'refused', sentence: 'No reason was given. Try again.' }],
    ['a refusal for stored results', { unsaved: true, refusal: { kind: 'results', sentence: '', question: { name: 'demo', message: '', results: [] } } }, { state: 'refused', sentence: 'Saving would remove stored results. Choose Save to decide.' }],
    ['no answer to a save, while the autosave goes on', { unsaved: true, refusal: { kind: 'interrupted', sentence: '' } }, { state: 'interrupted', again: true }],
    ['no answer to a save, without autosave', { unsaved: null, autosave: false, refusal: { kind: 'interrupted', sentence: '' } }, { state: 'interrupted', again: false }],
    ['no promise to try again while the autosave waits for a calculation', { unsaved: true, readOnly: 'solving', refusal: { kind: 'interrupted', sentence: '' } }, { state: 'interrupted', again: false }],
    ['unknown while the server has another project open', { otherProject: true }, { state: 'unknown', otherProject: true }],
    ['saved again once the work of a refused save is gone', { refusal: LOCKED }, { state: 'saved' }],
    ['unknown, never saved, when the question failed', { unsaved: null }, { state: 'unknown', otherProject: false }],
    ['nothing before the first answer', { unsaved: undefined }, null],
    ['nothing for an unnamed network without edits', { project: null }, null],
    ['unsaved for an unnamed network with edits', { project: null, unsaved: true }, { state: 'unsaved' }],
    ['view only for a viewer', { readOnly: 'viewer', unsaved: true }, { state: 'viewOnly' }],
    ['view only while another user edits', { readOnly: 'locked-by-user' }, { state: 'viewOnly' }],
    ['not view only while it is calculated', { readOnly: 'solving', unsaved: true }, { state: 'unsaved' }],
  ])('%s', (_, over, state) => expect(saveStateOf(facts(over))).toEqual(state))
})

describe('useSave', () => {
  const undoInfo = vi.spyOn(networkApi, 'undoInfo')
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const wrapper = ({ children }: { children: ReactNode }) => <QueryClientProvider client={client}>{children}</QueryClientProvider>

  beforeEach(() => {
    client.clear()
    undoInfo.mockResolvedValue({ depth: 1, unsaved: true } as Awaited<ReturnType<typeof networkApi.undoInfo>>)
    useUIStore.setState({ currentProject: 'demo', projectName: 'demo', saveHeldForResults: false, projectMismatch: null })
    useUIStore.getState().setLockState(WRITABLE)
    useSaveActivity.setState({ saving: [], refused: null, autosaves: false })
  })
  afterEach(cleanup)

  it('follows the save of whoever started it', async () => {
    const { result } = renderHook(() => useSave(), { wrapper })
    await waitFor(() => expect(result.current.save).toEqual({ state: 'unsaved' }))
    act(() => useSaveActivity.setState({ saving: ['demo'] }))
    expect(result.current.save).toEqual({ state: 'saving' })
    expect(result.current.saving).toBe(false)
  })

  it('shows a refusal on its own project only', async () => {
    useSaveActivity.setState({ refused: { project: 'other', refusal: LOCKED, at: 0 } })
    const { result } = renderHook(() => useSave(), { wrapper })
    await waitFor(() => expect(result.current.save).toEqual({ state: 'unsaved' }))
    act(() => useSaveActivity.setState({ refused: { project: 'demo', refusal: LOCKED, at: 0 } }))
    expect(result.current.save).toEqual({ state: 'refused', sentence: 'Ada is editing.' })
  })

  it('says "saved" after an autosave, which keeps the undo steps', async () => {
    undoInfo.mockResolvedValue({ depth: 2, unsaved: true, in_file: true })
    const { result } = renderHook(() => useSave(), { wrapper })
    await waitFor(() => expect(result.current.save?.state).toBe('saved'))
  })

  it('does not bring an old refusal back at the next edit', async () => {
    useSaveActivity.setState({ refused: { project: 'demo', refusal: LOCKED, at: 0 } })
    undoInfo.mockResolvedValue({ depth: 0, unsaved: false, in_file: true })
    const { result } = renderHook(() => useSave(), { wrapper })
    await waitFor(() => expect(result.current.save?.state).toBe('saved'))
    undoInfo.mockResolvedValue({ depth: 1, unsaved: true, in_file: false })
    await act(() => client.invalidateQueries())
    await waitFor(() => expect(result.current.save).toEqual({ state: 'unsaved' }))
  })

  it('keeps a refusal that is newer than the last answer', async () => {
    undoInfo.mockResolvedValue({ depth: 0, unsaved: false, in_file: true })
    const { result } = renderHook(() => useSave(), { wrapper })
    await waitFor(() => expect(result.current.save?.state).toBe('saved'))
    act(() => useSaveActivity.setState({ refused: { project: 'demo', refusal: LOCKED, at: Date.now() + 1000 } }))
    expect(useSaveActivity.getState().refused).not.toBeNull()
  })

  it('tells of the first save of a network without a name', async () => {
    useUIStore.setState({ currentProject: null })
    const { result } = renderHook(() => useSave(), { wrapper })
    act(() => useSaveActivity.setState({ saving: [null] }))
    expect(result.current.save).toEqual({ state: 'saving' })
    act(() => useSaveActivity.setState({ saving: [], refused: { project: null, refusal: LOCKED, at: Date.now() } }))
    await waitFor(() => expect(result.current.save).toEqual({ state: 'refused', sentence: 'Ada is editing.' }))
  })

  it('does not say "saved" when the server stops answering', async () => {
    undoInfo.mockRejectedValue(new Error('no network'))
    const { result } = renderHook(() => useSave(), { wrapper })
    await waitFor(() => expect(result.current.save).toEqual({ state: 'unknown', otherProject: false }))
  })
})
