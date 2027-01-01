// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
// The search and the list of keys of the new page frame, with today's commands behind them.
import { useMemo, useState } from 'react'
import { HIT_LIMIT, fuzzyFilter, useCommands, useParameterCommands, type Command, type CommandKind, type PaletteMode } from '../components/CommandPalette'
import { takePaletteSeed } from '../catalogue/openParameter'
import { focusPage } from '../frame/Frame'
import { shortcuts } from '../frame/keys'
import { Search } from '../frame/Search'
import { Shortcuts } from '../frame/Shortcuts'
import { GROUPS, STEPS } from '../frame/steps'
import { useOpenProjectIsStudy, useOpenProjectKind } from '../hooks/useOpenProjectKind'
import { useDecisionStore } from '../pages/decision/decisionStore'
import { useUIStore } from '../store/uiStore'
import type { SearchHit } from '../ui/contracts'
import { Dialog } from '../ui/Dialog'
import { STUDY_KIND } from '../utils/projectActions'
import { openStep } from './openStep'

/** Pages that a command of today opens already. */
const BY_COMMAND = new Set(['result', 'projects', 'project', 'versions', 'scenarios', 'compare', 'queue', 'settings'])

const KIND: Record<CommandKind, SearchHit['kind']> = {
  action: 'command', step: 'step', project: 'project', snapshot: 'version', asset: 'unit', parameter: 'value',
}

/** The steps and pages that fit the open project, as the sidebar of today offers them. */
function useStepCommands(): Command[] {
  const mode = useUIStore(s => s.uiMode)
  const project = useUIStore(s => s.currentProject)
  const kind = useOpenProjectKind()
  const decision = useDecisionStore(s => s.active)
  return useMemo(() => STEPS.filter(({ id, modes }) => {
    if (!modes.includes(mode) || BY_COMMAND.has(id)) return false
    if (id === 'library') return true
    if (!project) return false
    if (id === 'dynamics') return kind === undefined || kind === STUDY_KIND
    if (id === 'decision') return decision?.project === project
    return kind !== STUDY_KIND
  }).map(s => ({
    id: `step-${s.id}`,
    kind: 'step' as const,
    title: s.name,
    subtitle: s.group ? GROUPS[s.group] : undefined,
    icon: null,
    run: () => openStep(s.id, mode),
  })), [mode, project, kind, decision])
}

function OpenSearch({ mode, onClose, onConfirm }: { mode: PaletteMode; onClose: () => void; onConfirm: (c: Command) => void }) {
  const [text, setText] = useState(takePaletteSeed)
  const commands = useCommands(mode)
  const steps = useStepCommands()
  const values = useParameterCommands(mode, text)
  // The steps apart: the filter keeps only so many hits, and they must not push out a part of the site.
  // One hit over the limit shows that there are more.
  const best = useMemo(() => fuzzyFilter(commands, text, HIT_LIMIT + 1), [commands, text])
  const more = !!text.trim() && best.length > HIT_LIMIT
  const found = useMemo(
    () => [...(mode === 'all' ? fuzzyFilter(steps, text) : []), ...(more ? best.slice(0, HIT_LIMIT) : best), ...values],
    [mode, steps, best, more, values, text],
  )
  const hits = found.map((c): SearchHit => ({
    id: c.id,
    kind: KIND[c.kind],
    label: c.title,
    // The second line of a value nothing can open says why.
    detail: c.disabled ? undefined : c.subtitle,
    disabled: c.disabled ? c.subtitle || 'Nothing to open' : undefined,
    note: c.hint,
    // Where Enter opens the explanation already, there is no second way to name.
    guide: !!c.guide && !c.guideOnly,
  }))
  const command = (hit: SearchHit) => found.find(c => c.id === hit.id)
  return (
    <Search
      hits={hits}
      more={more}
      onClose={onClose}
      onGuide={hit => { command(hit)?.guide?.(); onClose() }}
      onPick={hit => {
        const c = command(hit)
        if (!c) return
        if (c.confirm) { onConfirm(c); return }
        void c.run()
        onClose()
        // After the dialog has given the focus back to where it was opened.
        if (hit.kind === 'step') setTimeout(focusPage)
      }}
      onText={setText}
      only={mode === 'projects' ? 'project' : undefined}
      open
      text={text}
    />
  )
}

export function NewSearch() {
  const mode = useUIStore(s => s.paletteMode)
  const setMode = useUIStore(s => s.setPaletteMode)
  // Asked here, so that the question stays when the search closes.
  const [asked, setAsked] = useState<Command | null>(null)
  return (
    <>
      {mode && <OpenSearch key={mode} mode={mode} onClose={() => setMode(null)} onConfirm={c => { setAsked(c); setMode(null) }} />}
      {asked?.confirm && (
        <Dialog
          actions={[{ label: 'Cancel', onClick: () => setAsked(null) }]}
          main={{ label: asked.confirm.confirmLabel, onClick: () => { setAsked(null); void asked.run() } }}
          onClose={() => setAsked(null)}
          open
          title={asked.confirm.title}
        >
          <p>{asked.confirm.message}</p>
        </Dialog>
      )}
    </>
  )
}

export function OpenShortcuts() {
  const open = useUIStore(s => s.shortcutsOpen)
  const setOpen = useUIStore(s => s.setShortcutsOpen)
  const expert = useUIStore(s => s.uiMode === 'expert')
  const isStudy = useOpenProjectIsStudy()
  return <Shortcuts onClose={() => setOpen(false)} open={open} shortcuts={shortcuts(expert || isStudy)} />
}

/** Both windows. They open over the whole app, outside the frame, so they carry its size themselves. */
export function NewWindows() {
  const mode = useUIStore(s => s.uiMode)
  return <div className="contents" data-size={mode}><NewSearch /><OpenShortcuts /></div>
}
