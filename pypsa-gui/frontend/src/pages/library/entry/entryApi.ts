// SPDX-License-Identifier: MIT
import client, { formatApiDetail } from '../../../api/client'
import type { LibraryItem } from '../../../api/commercial'
import type { ReferenceDetail } from '../../../api/libraryReferences'
import { VIEWER_MUTATION_MESSAGE } from '../../../utils/viewerAccess'
import { useUIStore } from '../../../store/uiStore'
import { libraryEntryText as w } from '../../../texts/pages/libraryEntry'

export function safeSource(raw: string): URL | null {
  if (!raw.startsWith('https://') || /[\s\\\u0000-\u001f\u007f]/.test(raw)) return null
  try {
    const url = new URL(raw)
    const authority = raw.slice('https://'.length).split(/[/?#]/, 1)[0]
    return url.protocol === 'https:' && url.hostname && !authority.includes('@') && !url.username && !url.password ? url : null
  } catch {
    return null
  }
}

export interface ReferenceSelector { id: string; technology: string; year: number }
export function referenceSelector(id: string): ReferenceSelector | null {
  const match = /^reference:([^:]+):([a-z\d-]+):(\d{4})$/.exec(id)
  return match ? { id: match[1], technology: match[2], year: Number(match[3]) } : null
}

export interface SavedSelector { kind: 'tariff' | 'contract'; name: string; version: number }
export function savedSelector(id: string, version: number | string | null): SavedSelector | null {
  const match = /^item:(tariff|contract):(.+)$/.exec(id)
  if (!match || typeof version !== 'number' || !Number.isSafeInteger(version) || version < 1) return null
  return { kind: match[1] === 'tariff' ? 'tariff' : 'contract', name: match[2], version }
}

// These native GETs need quiet error handling on this page, so a private
// entry's identifiers or details never reach the global error notifications.
export function readReference(reference: ReferenceSelector, signal?: AbortSignal): Promise<ReferenceDetail> {
  return client.get<ReferenceDetail>(`/library/references/${encodeURIComponent(reference.technology)}/${reference.year}`,
    { signal, skipErrorToast: true }).then(r => r.data)
}

export function readItem(item: SavedSelector, signal?: AbortSignal): Promise<LibraryItem> {
  return client.get<LibraryItem>(`/library/items/${item.kind}/${encodeURIComponent(item.name)}`,
    { signal, params: { version: item.version }, skipErrorToast: true }).then(r => r.data)
}

function response(error: unknown) {
  return (error as { response?: { status?: number; data?: { detail?: unknown; code?: string } } } | null)?.response
}
export function unavailable(error: unknown): boolean {
  return response(error)?.status === 403 || response(error)?.status === 404
}
export function stalePreview(error: unknown): boolean {
  const res = response(error)
  const detail = res?.data?.detail as { error_kind?: unknown } | undefined
  return res?.status === 409 && (detail?.error_kind === 'edit_preview_stale' || res.data?.code === 'edit_preview_stale')
}
export function refusal(error: unknown, fallback: string): string {
  const detail = response(error)?.data?.detail
  if (detail != null) return formatApiDetail(detail, fallback)
  return error instanceof Error && error.message ? error.message : fallback
}

type ActiveProject = Pick<ReturnType<typeof useUIStore.getState>, 'currentProject' | 'projectMismatch' | 'projectSwitchInProgress' | 'readOnlyReason'>
export function writeReason(projectId: string | null, state: ActiveProject): string | undefined {
  if (state.readOnlyReason === 'viewer') return VIEWER_MUTATION_MESSAGE
  if (!projectId) return w.openProject
  if (state.projectSwitchInProgress) return w.switching
  if (state.currentProject !== projectId || state.projectMismatch) return w.notOpen
  if (state.readOnlyReason === 'locked-by-user') return w.otherEditor
  if (state.readOnlyReason === 'solving') return w.solving
}

export function referenceTarget(ref: NonNullable<ReferenceDetail['reference']>): 'Generator' | 'Link' | undefined {
  switch (ref.capacity_basis_code) {
    case 'output_electric':
    case 'output_electric_ac':
    case 'output_electric_dc': return 'Generator'
    case 'input_electric': return 'Link'
    default: return undefined
  }
}
