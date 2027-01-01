// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
// The Save of the header (button and Ctrl+S) and what the header says about it.
// It listens to the keyboard: call it once in the app.
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useCallback, useEffect, useRef, useState } from 'react'
import toast from 'react-hot-toast'
import { networkApi } from '../api/network'
import { projectsApi } from '../api/projects'
import type { StoredResultsQuestion } from '../components/StoredResultsDialog'
import { appLog } from '../store/simulationStore'
import { useUIStore } from '../store/uiStore'
import type { SaveState, UseSave } from '../ui/contracts'
import type { ReadOnlyReason } from '../utils/lockState'
import { evaluateMutation } from '../utils/mutationGuard'
import { downloadProjectBundle, type BundleSaveResult } from '../utils/projectActions'
import { mismatchSentence } from '../utils/projectMismatch'
import { nk } from '../utils/queryKeys'
import { persistProject, raiseOtherProject, readSaveRefusal, useSaveActivity, type SaveRefusal } from '../utils/saveProject'

/** What is known about the open project, from which `saveStateOf` makes one state. */
export interface SaveFacts {
  project: string | null
  readOnly: ReadOnlyReason
  /** The server has another project open: what it says is about that one. */
  otherProject: boolean
  /** Null = the last question to the server failed; undefined = no answer yet. */
  unsaved: boolean | null | undefined
  saving: boolean
  refusal: SaveRefusal | null
  /** The autosave's clock runs. */
  autosave: boolean
  savedAt?: string
}

/** Never "saved" without the server's word for it: a failed question is a state of its own. */
export function saveStateOf(f: SaveFacts): SaveState | null {
  if (f.readOnly === 'viewer' || f.readOnly === 'locked-by-user') return { state: 'viewOnly' }
  if (f.saving) return { state: 'saving' }
  if (f.otherProject) return { state: 'unknown' }
  // A refusal is about work that is not saved.
  if (f.refusal && f.unsaved !== false) {
    if (f.refusal.kind === 'interrupted') return { state: 'interrupted', again: f.autosave && f.readOnly === 'writable' }
    return {
      state: 'refused',
      sentence: f.refusal.kind === 'results'
        ? 'Saving would remove stored results. Choose Save to decide.'
        : f.refusal.sentence || 'No reason was given. Try again.',
    }
  }
  if (f.unsaved === undefined) return null
  if (f.unsaved === null) return { state: 'unknown' }
  if (f.unsaved) return { state: 'unsaved' }
  // An unnamed network without edits was never saved.
  return f.project ? { state: 'saved', at: f.savedAt } : null
}

function useSaveState(): SaveState | null {
  const project = useUIStore(s => s.currentProject)
  const readOnly = useUIStore(s => s.readOnlyReason)
  const held = useUIStore(s => s.saveHeldForResults)
  const otherProject = useUIStore(s => !!project && s.projectMismatch?.tab === project)
  const autosave = useSaveActivity(s => s.autosaves)
  const savedAt = useUIStore(s => (project ? s.lastSavedByProject[project] : undefined))
  const saving = useSaveActivity(s => s.saving.includes(project))
  const refused = useSaveActivity(s => s.refused)
  const { data, isError, dataUpdatedAt } = useQuery({
    queryKey: nk(project, 'undoInfo'),
    queryFn: networkApi.undoInfo,
    refetchInterval: 3000,
    staleTime: 0,
  })
  const inFile = data && (data.in_file ?? !data.unsaved)
  const unsaved = held || (isError ? null : data && !inFile)
  // Saved some other way, undone or loaded again: a later edit must not bring the old refusal back.
  useEffect(() => {
    if (unsaved !== false) return
    useSaveActivity.setState(s => (s.refused?.project === project && s.refused.at < dataUpdatedAt ? { refused: null } : {}))
  }, [unsaved, project, dataUpdatedAt])
  return saveStateOf({
    project,
    readOnly,
    otherProject,
    unsaved,
    saving,
    refusal: refused && refused.project === project ? refused.refusal : null,
    autosave,
    savedAt,
  })
}

export function useSave(): UseSave {
  const currentProject = useUIStore(s => s.currentProject)
  const projectName = useUIStore(s => s.projectName)
  const readOnly = useUIStore(s => s.readOnly)
  const readOnlyReason = useUIStore(s => s.readOnlyReason)
  const { setCurrentProject, setProjectName, addTab, markProjectSaved } = useUIStore.getState()
  const queryClient = useQueryClient()
  const save = useSaveState()

  // Save = write the network to the project on the server AND hand over the
  // bundle (.pypsaproj.zip) through the browser's save dialog. The server
  // clears the undo stack: the saved state is the new baseline.
  const [justSaved, setJustSaved] = useState(false)
  // Track the justSaved timer so we can clear it on unmount — otherwise
  // a save that completes just before navigation triggers a 1.5s state-update
  // on an unmounted header and React 18 logs a warning. The ref persists
  // across re-renders; the cleanup effect catches both unmount and re-saves
  // that override an in-flight flash.
  const justSavedTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null)
  useEffect(() => () => {
    if (justSavedTimerRef.current) clearTimeout(justSavedTimerRef.current)
  }, [])
  const [resultsQuestion, setResultsQuestion] = useState<StoredResultsQuestion | null>(null)
  const saveMut = useMutation({
    mutationFn: async ({ name, replaceResults = false }: { name: string; replaceResults?: boolean }) => {
      // rebind=true because onSuccess promotes the saved name to the active
      // project (first save / Save As): the backend must follow, so that later
      // saves don't 409 on a stale bind.
      const { result, layoutHint } = await persistProject(name, expect => (replaceResults
        ? projectsApi.save(name, false, true, expect, true, false, true)
        : projectsApi.save(name, false, true, expect, true)), currentProject)
      // Bundle download happens immediately after the backend write so a
      // hardware/network failure during download still leaves a valid project
      // on the server — the user can re-export from Project → Export later.
      // No options → use cache-first behaviour: prompt only on the first save
      // for this project, write directly to the chosen file thereafter.
      let downloadMode: BundleSaveResult = 'cancelled'
      try {
        downloadMode = await downloadProjectBundle(result.saved)
      } catch (e) {
        appLog('WARN', `Bundle download failed (server save still succeeded): ${String((e as Error)?.message ?? e)}`)
      }
      return { ...result, downloadMode, layoutHint }
    },
    onSuccess: (result) => {
      const tsCols = result.ts_columns_saved ?? 0
      appLog('INFO', `Save '${result.saved}': ${result.bus_count} buses, ${tsCols} ts columns`)
      const suffix = result.downloadMode === 'cancelled'
        ? ' (server only)'
        : result.downloadMode === 'download' ? ' — downloaded'
        : result.downloadMode === 'reused' ? ' — updated saved file'
        : '' // 'picker' — first save / location chosen
      if (!result.side_files_warning) toast.success(`Saved · ${result.saved}${suffix}${result.layoutHint}`)
      setJustSaved(true)
      // Cancel any in-flight flash timer before scheduling a new one so
      // back-to-back saves don't queue multiple deferred resets.
      if (justSavedTimerRef.current) clearTimeout(justSavedTimerRef.current)
      justSavedTimerRef.current = setTimeout(() => {
        setJustSaved(false)
        justSavedTimerRef.current = null
      }, 1500)
      // Promote the just-saved project to the active project / open tab when
      // this was the first save (no currentProject yet). Without this, the
      // next Ctrl+S would prompt for a name again instead of overwriting.
      if (currentProject !== result.saved) {
        setCurrentProject(result.saved)
        setProjectName(result.saved)
        addTab(result.saved)
      }
      // Stamp the save time so StatusBar / ProjectSection can render
      // "Saved Xm ago" without polling the backend.
      markProjectSaved(result.saved)
      // Depth counter polls every 3s; force-refresh so the badge clears now.
      // Scope to the just-saved project (which becomes the active project on a
      // first save) so a background project's depth badge isn't disturbed.
      queryClient.invalidateQueries({ queryKey: nk(result.saved, 'undoInfo') })
      queryClient.invalidateQueries({ queryKey: ['projects'] })
      // The compare view caches per-project state keyed ['compare-state', name].
      // A save changes the saved-state the compare endpoint reads from disk —
      // invalidate so an open Compare panel reflects the new numbers instead
      // of waiting out its staleTime.
      queryClient.invalidateQueries({ queryKey: ['compare-state', result.saved] })
    },
    onError: (e: unknown, { name }) => {
      const refusal = readSaveRefusal(e, name)
      raiseOtherProject(refusal)
      if (refusal.kind === 'results') {
        setResultsQuestion(refusal.question)
        return
      }
      if (refusal.kind === 'otherProject') {
        toast.error(`Can't save “${refusal.tab ?? 'the project'}”: the backend is on a different project. Reload it to resync.`)
        return
      }
      if (refusal.kind === 'refused') {
        // The backend's own sentence (a study in flight, another user's lock).
        toast.error(refusal.sentence)
        return
      }
      if (refusal.kind === 'empty') {
        toast.error('Cannot save: network is empty. Load the project first.')
        return
      }
      toast.error('Save failed')
      appLog('ERROR', `Save failed: ${String((e as Error)?.message ?? e)}`)
    },
  })

  const saveNow = useCallback(() => {
    // A2: while this tab and the backend disagree about the open project, a
    // save would write the backend's network under this tab's name.
    const mismatch = useUIStore.getState().projectMismatch
    if (mismatch) {
      toast.error(mismatchSentence(mismatch))
      return
    }
    // Read-only guard — the keyboard shortcut (Ctrl+S) bypasses the disabled
    // button, so block here too while another user holds the edit lock, or a
    // queue job is solving this project. Routed through evaluateMutation (not
    // a hand-rolled check) so the message names the real reason.
    const verdict = evaluateMutation(readOnly, readOnlyReason)
    if (!verdict.allowed) {
      toast.error(verdict.blockedMessage!)
      return
    }
    // No active project yet ⇒ prompt for a name and save under that. Avoids
    // dead-ending the user with a "create a project first" instruction —
    // they already have a network in memory and just want to save it.
    let name = currentProject
    if (!name) {
      // Default name comes from the header's editable project name (which
      // the user may have already changed) — slugify-light so the path is
      // safe. Empty input cancels the save.
      const suggestion = (projectName || 'untitled').trim().replace(/\s+/g, '_')
      const answer = window.prompt('Name this project to save it:', suggestion)
      if (answer === null) return  // user clicked Cancel
      name = answer.trim()
      if (!name) {
        toast.error('Save cancelled — name is required.')
        return
      }
    }
    saveMut.mutate({ name })
  }, [currentProject, projectName, saveMut, readOnly, readOnlyReason])

  // Global Ctrl+S / Cmd+S shortcut for save
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key === 's' && !e.shiftKey) {
        const tag = (e.target as HTMLElement)?.tagName
        if (tag === 'INPUT' || tag === 'TEXTAREA' || (e.target as HTMLElement)?.isContentEditable) return
        e.preventDefault()
        saveNow()
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [saveNow])

  return {
    save,
    saveNow,
    saving: saveMut.isPending,
    justSaved,
    removesResults: resultsQuestion && {
      question: resultsQuestion,
      onSaveAnyway: () => { setResultsQuestion(null); saveMut.mutate({ name: resultsQuestion.name, replaceResults: true }) },
      onSaveAs: name => { setResultsQuestion(null); saveMut.mutate({ name }) },
      onCancel: () => setResultsQuestion(null),
    },
  }
}
