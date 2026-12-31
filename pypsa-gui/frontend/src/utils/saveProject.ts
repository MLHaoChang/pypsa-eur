// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
// One way to save the open network under its own name: the header's Save, the
// sidebar's save and autosave, and the save before a project is left.
// Not here yet: a new project or a copy, and the save of the solve queue panel.
import { create } from 'zustand'
import { formatApiDetail } from '../api/client'
import type { SaveResult } from '../api/types'
import { storedResultsQuestion, type StoredResultsQuestion } from '../components/StoredResultsDialog'
import { flushPendingMapLayoutToServer } from '../pages/mapLayoutStore'
import { flushPendingSitesToServer } from '../site3d/sitesStore'
import { appLog } from '../store/simulationStore'
import { useUIStore } from '../store/uiStore'
import { flushPendingEdgeDeletes } from './pendingEdgeDeletes'

/** Why a save did not happen. `sentence` is the server's own, '' where it gave none. */
export type SaveRefusal =
  /** Saving would remove stored results: the user decides. */
  | { kind: 'results'; question: StoredResultsQuestion; sentence: string }
  /** The server has another project open. `tab` and `backend` as it named them. */
  | { kind: 'otherProject'; sentence: string; tab?: string; backend?: string }
  | { kind: 'refused'; sentence: string }
  /** A plain 409: the network in memory is empty. */
  | { kind: 'empty'; sentence: string }
  /** No answer came: whether the server saved is not known. */
  | { kind: 'interrupted'; sentence: '' }
  | { kind: 'failed'; sentence: string }

export function readSaveRefusal(e: unknown, name: string): SaveRefusal {
  const response = (e as { response?: { status?: number; data?: { detail?: unknown } } } | null)?.response
  const raw = response?.data?.detail
  // A structured refusal (`study_in_flight`, `project_locked`, ...) is a dict
  // whose `message` is the sentence.
  const structured = typeof raw === 'object' && raw !== null && !Array.isArray(raw)
  const sentence = structured ? formatApiDetail(raw) : typeof raw === 'string' ? raw : ''
  const question = storedResultsQuestion(e, name)
  if (question) return { kind: 'results', question, sentence }
  if (response?.status === 409) {
    if (/bound to project/i.test(sentence)) {
      const bound = /bound to project '([^']+)', not '([^']+)'/i.exec(sentence)
      return { kind: 'otherProject', sentence, backend: bound?.[1], tab: bound?.[2] }
    }
    return structured ? { kind: 'refused', sentence } : { kind: 'empty', sentence }
  }
  // axios sets `request` and no `response` when no answer came.
  if (!response && (e as { request?: unknown } | null)?.request) return { kind: 'interrupted', sentence: '' }
  return { kind: 'failed', sentence }
}

/** The server named its binding: raise the mismatch now (the banner, the write block), not at the next sample. */
export function raiseOtherProject(refusal: SaveRefusal): void {
  if (refusal.kind !== 'otherProject' || !refusal.tab || !refusal.backend) return
  const ui = useUIStore.getState()
  if (refusal.tab === ui.currentProject) ui.setProjectMismatch({ tab: refusal.tab, backend: refusal.backend })
}

/** The save under way and the last one that failed, whoever started it. For the save state in the header. */
interface SaveActivity {
  /** The project open at each save under way; null = a network without a name. */
  saving: readonly (string | null)[]
  /** Until a save of the same project succeeds, or the server says that nothing is unsaved after `at`. */
  refused: { project: string | null; refusal: SaveRefusal; at: number } | null
  /** The autosave is on and its clock runs. */
  autosaves: boolean
}
export const useSaveActivity = create<SaveActivity>(() => ({ saving: [], refused: null, autosaves: false }))

const without = (open: readonly (string | null)[], project: string | null) => {
  const at = open.indexOf(project)
  return open.filter((_, i) => i !== at)
}

export interface Persisted {
  result: SaveResult
  /** For the toast: '' when there was no layout to write. */
  layoutHint: string
}

/**
 * Save the open network as `name`, with what stands beside it: the diagram, the
 * 3D sites and the map. `send` makes the request, for each caller has its own
 * flags; it is given `expect`, the name to assert when the open project is
 * saved under its own name, so that the server refuses (409) when it has
 * another project open. A save under another name on purpose has none.
 * Throws what `send` throws; `readSaveRefusal` reads it.
 */
export async function persistProject(
  name: string,
  send: (expect: string | undefined) => Promise<SaveResult>,
  previousProject: string | null = useUIStore.getState().currentProject,
): Promise<Persisted> {
  // Read before the first wait: after a project switch the old name must still be asserted.
  const expect = name === useUIStore.getState().currentProject ? name : undefined
  useSaveActivity.setState(s => ({ saving: [...s.saving, previousProject] }))
  try {
    // Commit any line/link delete still inside its 5 s undo window first. Until
    // it fires, the backend network still holds the edge that the canvas already
    // removed, and the file we write disagrees with what the user sees.
    const drained = await flushPendingEdgeDeletes()
    if (drained.flushed || drained.failed) {
      appLog(drained.failed ? 'WARN' : 'INFO',
        `Committed ${drained.flushed} pending edge delete(s) before saving “${name}”` +
        (drained.failed ? ` · ${drained.failed} failed` : ''))
    }
    const result = await send(expect)
    const layoutHint = await saveBeside(result.saved, previousProject)
    useSaveActivity.setState(s => s.refused?.project === previousProject ? { refused: null } : {})
    return { result, layoutHint }
  } catch (e) {
    const refusal = readSaveRefusal(e, name)
    if (refusal.kind === 'results') useUIStore.getState().noteSaveHeldForResults(name)
    useSaveActivity.setState({ refused: { project: previousProject, refusal, at: Date.now() } })
    throw e
  } finally {
    useSaveActivity.setState(s => ({ saving: without(s.saving, previousProject) }))
  }
}

/**
 * AFTER the network save: the project folder must exist before the server takes
 * these (it answers 404 without one). A change still inside its debounce would
 * else be lost when the tab closes, and a save under another name re-homes the
 * waiting documents to it. None of them fails the save; each says so in the log.
 */
async function saveBeside(saved: string, previousProject: string | null): Promise<string> {
  let layoutHint = ''
  try {
    // Imported here because TopologyCanvas imports the project API.
    const { flushPendingLayoutToServer } = await import('../pages/TopologyCanvas')
    const r = await flushPendingLayoutToServer(saved)
    if (r.status === 'server') {
      appLog('INFO', `Layout saved · ${r.nodes} node(s) + ${r.edges} edge(s) → layout.json`)
      layoutHint = ` · layout: ${r.nodes}n/${r.edges}e`
    } else if (r.status === 'local') {
      appLog('WARN', `Layout server write failed — kept ${r.nodes} node(s) + ${r.edges} edge(s) in localStorage`)
      layoutHint = ' · ⚠ layout to localStorage only'
    }
  } catch (e) {
    appLog('WARN', `Layout flush failed for '${saved}': ${String((e as Error)?.message ?? e)}`)
    layoutHint = ' · ⚠ layout flush failed'
  }
  try {
    const r = await flushPendingSitesToServer(saved, { previousProject })
    if (r.status === 'local') appLog('WARN', 'Sites server write failed — kept the site document in localStorage')
  } catch (e) {
    appLog('WARN', `Sites flush failed: ${e instanceof Error ? e.message : String(e)}`)
  }
  try {
    const r = await flushPendingMapLayoutToServer(saved, { previousProject })
    if (r.status === 'local') appLog('WARN', 'Map layout server write failed — kept the routes in localStorage')
  } catch (e) {
    appLog('WARN', `Map layout flush failed: ${e instanceof Error ? e.message : String(e)}`)
  }
  return layoutHint
}
