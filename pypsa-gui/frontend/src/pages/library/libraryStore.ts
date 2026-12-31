// SPDX-License-Identifier: MIT
import { create } from 'zustand'
import type { Entry } from './api'

export type Fit = 'yes' | 'no' | 'unknown'
export interface LibraryProject {
  id: string
  fits: Readonly<Record<string, Fit>>
  kinds?: Readonly<Record<string, string>>
}

export function entryFit(entry: Entry, project?: LibraryProject): Fit {
  return project && Object.prototype.hasOwnProperty.call(project.fits, entry.id) ? project.fits[entry.id] : 'unknown'
}

export function canonicalKind(entry: Entry, project?: LibraryProject): string {
  return project?.kinds && Object.prototype.hasOwnProperty.call(project.kinds, entry.id) ? project.kinds[entry.id] : entry.kind
}

export function safeReturnPath(path: string | null): string | null {
  if (!path?.startsWith('/') || /^\/(?:\/|\\|%(?:25|2f|5c))/i.test(path) || /[\\\u0000-\u001f\u007f]/.test(path)) return null
  const origin = 'https://library.invalid'
  try {
    const url = new URL(path, origin)
    return url.origin === origin && !url.pathname.startsWith('//') ? path : null
  } catch {
    return null
  }
}

interface LibraryState {
  scope: string | null
  compared: string[]
  focus: { address: string; id: string } | null
  toggle: (scope: string, id: string) => void
  select: (scope: string, visible: readonly string[], selection: readonly string[]) => void
  remember: (scope: string, address: string, id: string) => void
  clearFocus: (scope: string) => void
  clear: () => void
}

const empty = { scope: null, compared: [], focus: null }

/** Session selections travel from results to an entry and back within the same library scope. */
export const useLibraryStore = create<LibraryState>(set => ({
  ...empty,
  toggle: (scope, id) => set(state => {
    const same = state.scope === scope
    const compared = same ? state.compared : []
    return { scope, focus: same ? state.focus : null,
      compared: compared.includes(id) ? compared.filter(value => value !== id) : [...compared, id] }
  }),
  select: (scope, visible, selection) => set(state => {
    const same = state.scope === scope
    const retained = same ? state.compared.filter(id => !visible.includes(id)) : []
    return { scope, focus: same ? state.focus : null, compared: [...new Set([...retained, ...selection])] }
  }),
  remember: (scope, address, id) => set(state => ({
    scope, compared: state.scope === scope ? state.compared : [], focus: { address, id },
  })),
  clearFocus: scope => set(state => state.scope === scope ? { focus: null } : state),
  clear: () => set(empty),
}))
