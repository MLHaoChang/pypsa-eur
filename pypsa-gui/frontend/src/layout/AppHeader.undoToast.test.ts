// M10's rule, which shipped without a test (IEEE 39-bus review, N-f).
//
// The axios interceptor already toasts a structured 409's own sentence — the
// study-in-flight refusal names the study that is running — so the undo
// button must not add "Nothing to undo" after it. Every other failure is the
// empty-stack case and has no server sentence of its own.
import { describe, expect, it, vi } from 'vitest'
import toast from 'react-hot-toast'
import { QueryClient } from '@tanstack/react-query'
import { announceUndo, invalidateAfterUndo, undoErrorMessage } from './AppHeader'
import { nk } from '../utils/queryKeys'

const err = (status?: number) => ({ response: { status } })

describe('undoErrorMessage', () => {
  it('says nothing on a 409 — the interceptor already spoke', () => {
    expect(undoErrorMessage(err(409))).toBeNull()
  })

  it('names the empty stack on every other failure', () => {
    expect(undoErrorMessage(err(400))).toBe('Nothing to undo')
    expect(undoErrorMessage(err(500))).toBe('Nothing to undo')
    expect(undoErrorMessage(err(undefined))).toBe('Nothing to undo')
    expect(undoErrorMessage(new Error('network down'))).toBe('Nothing to undo')
    expect(undoErrorMessage(undefined)).toBe('Nothing to undo')
  })
})

vi.mock('react-hot-toast', () => ({ default: Object.assign(vi.fn(), { success: vi.fn(), error: vi.fn(), custom: vi.fn() }) }))

describe('announceUndo', () => {
  it('names what went with the undone step, and says nothing more when nothing did', () => {
    announceUndo({ remaining: 1 })
    expect(toast.success).toHaveBeenCalledWith('Undone · 1 step left')
    expect(toast).not.toHaveBeenCalled()
    announceUndo({ remaining: 2, notes: ['“k2” left the settings.', 'And more.'] })
    expect(toast.success).toHaveBeenLastCalledWith('Undone · 2 steps left')
    expect(vi.mocked(toast).mock.calls[0][0]).toBe('“k2” left the settings. And more.')
  })
})

describe('invalidateAfterUndo', () => {
  it('refreshes the data-centre set-up an undo step restored, next to the network reads', () => {
    const qc = new QueryClient()
    const seen: unknown[] = []
    qc.invalidateQueries = ((f: { queryKey: unknown }) => { seen.push(f.queryKey); return Promise.resolve() }) as never
    invalidateAfterUndo(qc, ['loads', 'buses'], 'Site A')
    expect(seen).toContainEqual(nk('Site A', 'loads'))
    expect(seen).toContainEqual(nk('Site A', 'buses'))
    expect(seen).toContainEqual(nk('Site A', 'adequacy', 'eh_template'))
  })
})
