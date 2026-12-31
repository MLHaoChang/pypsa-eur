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
  compared: string[]
  focus: { address: string; id: string } | null
  toggle: (id: string) => void
  select: (visible: readonly string[], selection: readonly string[]) => void
  remember: (address: string, id: string) => void
  clearFocus: () => void
  clear: () => void
}

/** Session selections travel from results to an entry and back. The caller clears on workspace change. */
export const useLibraryStore = create<LibraryState>(set => ({
  compared: [],
  focus: null,
  toggle: id => set(({ compared }) => ({
    compared: compared.includes(id) ? compared.filter(value => value !== id) : [...compared, id],
  })),
  select: (visible, selection) => set(({ compared }) => ({
    compared: [...new Set([...compared.filter(id => !visible.includes(id)), ...selection])],
  })),
  remember: (address, id) => set({ focus: { address, id } }),
  clearFocus: () => set({ focus: null }),
  clear: () => set({ compared: [], focus: null }),
}))
