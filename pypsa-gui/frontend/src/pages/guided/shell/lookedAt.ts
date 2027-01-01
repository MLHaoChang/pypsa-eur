// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { useEffect } from 'react'
import { create } from 'zustand'

type Visits = Readonly<Record<string, true | undefined>>
interface LookedAt {
  visits: Readonly<Record<string, Visits | undefined>>
  /** Scope belongs to the frame and identifies an open project and scenario. */
  record: (scope: string, step: string, readable: boolean) => void
  move: (from: string, to: string) => void
}

export const useLookedAtStore = create<LookedAt>(set => ({
  visits: {},
  record: (scope, step, readable) => set(state => {
    const before = state.visits[scope]
    if (!!before?.[step] === readable) return state
    const next = { ...before }
    if (readable) next[step] = true
    else delete next[step]
    return { visits: { ...state.visits, [scope]: next } }
  }),
  move: (from, to) => set(state => {
    if (from === to || !Object.prototype.hasOwnProperty.call(state.visits, from)) return state
    const visits = { ...state.visits, [to]: { ...state.visits[to], ...state.visits[from] } }
    delete visits[from]
    return { visits }
  }),
}))

export function useLookedAt(scope: string | undefined, step: string, readable: boolean | undefined) {
  const record = useLookedAtStore(s => s.record)
  useEffect(() => { if (scope && readable !== undefined) record(scope, step, readable) }, [scope, step, readable, record])
}
