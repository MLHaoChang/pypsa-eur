// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://pypsa-eur.readthedocs.io>
// SPDX-License-Identifier: MIT
import { createContext, useContext, useState, type Dispatch, type ReactNode, type SetStateAction } from 'react'
import { createStore, useStore, type StoreApi } from 'zustand'

type Drafts = ReadonlyMap<string, unknown>
const DraftStore = createContext<StoreApi<Drafts> | null>(null)
const DraftScope = createContext<number | null>(null)

export function StepDrafts({ children }: { children: ReactNode }) {
  const [store] = useState(() => createStore<Drafts>(() => new Map()))
  return <DraftStore.Provider value={store}>{children}</DraftStore.Provider>
}

export function StepDraftScope({ id, children }: { id: number; children: ReactNode }) {
  return <DraftScope.Provider value={id}>{children}</DraftScope.Provider>
}

export function useStepDraftScope(): number | null {
  return useContext(DraftScope)
}

/** Keep an opened step's editable inputs for the lifetime of the frame. */
export function useStepDraft<T>(field: string, initial: T): [T, Dispatch<SetStateAction<T>>] {
  const store = useContext(DraftStore)
  const scope = useStepDraftScope()
  const [local] = useState(() => createStore<Drafts>(() => new Map()))
  const target = store && scope !== null ? store : local
  const key = `${scope}:${field}`
  const value = useStore(target, state => state.has(key) ? state.get(key) as T : initial)
  return [value, next => target.setState(state => {
    const before = state.has(key) ? state.get(key) as T : initial
    const after = typeof next === 'function' ? (next as (previous: T) => T)(before) : next
    if (Object.is(before, after)) return state
    const draft = new Map(state)
    if (Object.is(initial, after)) draft.delete(key)
    else draft.set(key, after)
    return draft
  }, true)]
}
