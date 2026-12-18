// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT

/** DC 14 S4: the campus as deployment units after creation. Expert edits it in
 *  the IT load's "Data-centre set-up" (`DcLayoutFields`); Guided reads a summary
 *  in section 4, Loads & demand, with "Edit in Expert ›" (`DcLayoutSummary`,
 *  UX (49) S4 Q1). A save is one `PUT .../dc-load` with `layout`, built from spec
 *  fields only: a blank count stays derived (GK A (54) S4 a). The layout lives
 *  in the campus electrical net alone, so a save moves no network value and
 *  adds no undo step; removing it asks once. */
import { useState } from 'react'
import { useUIStore } from '../../../store/uiStore'
import { Btn } from '../../../components/PageKit'
import { ConfirmDialog } from '../../../components/ConfirmDialog'
import { openDcLayoutInExpert } from '../../../layout/flowNavigation'
import {
  CLASS_LABEL, DC_LAYOUT_ANCHOR, draftBasis, layoutBody, layoutDraft, layoutErrors, suggestionHint, summaryWords,
  type ClassDraft, type CoreClass, type DuClass, type LayoutDraft,
} from '../dcLayout'
import { useDcLayout, useDcSpec, useSaveDcLoad } from './DcSetupFields'

const INPUT = 'h-6 rounded border border-border bg-bg px-1.5 text-xs text-text'
/** Before saving, by the button: the true next step (UX (49) S4 6 a); the panel's
 *  own stale line keeps its wording in S4. "Draft again" is the Campus file button. */
export const SAVE_NOTE = 'Saving puts the campus study out of date. Draft the campus file again with “Draft again” under Campus file, then run the study.'
export const REMOVE_TITLE = 'Remove the campus layout?'
export const REMOVE_WORDS = 'The schedule goes back to one row per transformer.'

const buildOutMw = (phases: { it_mw: number }[] | undefined) => Math.max(0, ...(phases ?? []).map(p => p.it_mw))

/** Where the layout comes from: stated in the project, or the template's lumped campus. */
export const LAYOUT_SOURCE = { entered: 'Entered', template: 'Template default · lumped campus' } as const

/** The Expert editor, under the IT load's "Data-centre set-up". */
export function DcLayoutFields() {
  const project = useUIStore(s => s.currentProject)
  const readOnly = useUIStore(s => s.readOnly)
  const spec = useDcSpec(project)
  const { spec: layout, resolved } = useDcLayout(project)
  const { save, refusal } = useSaveDcLoad(project ?? '')
  const [draft, setDraft] = useState<LayoutDraft | null>(null)
  const [confirm, setConfirm] = useState(false)
  if (!project || !spec) return null
  const on = layout != null
  const d = draft ?? layoutDraft(layout)
  const errors = draft ? layoutErrors(d) : []
  const itMw = buildOutMw(spec.phases)
  const setRow = (where: 'du' | 'core', k: string, f: keyof ClassDraft, v: string) =>
    setDraft({ ...d, [where]: { ...d[where], [k]: { ...(d[where] as Record<string, ClassDraft>)[k], [f]: v } } })
  const saveLayout = (body: Record<string, unknown> | null) =>
    save.mutate({ layout: body }, { onSuccess: () => { setDraft(null); setConfirm(false) } })

  const row = (where: 'du' | 'core', k: string, c: ClassDraft) => {
    const label = where === 'du' ? CLASS_LABEL[k as DuClass] : `${CLASS_LABEL[k as CoreClass]} (core unit)`
    const sized = where === 'du' ? resolved?.du[k as DuClass] : resolved?.core[k as CoreClass]
    // A class is its name over four inputs, so the table fits the Properties panel's width.
    return (
      <div key={`${where}-${k}`} role="row" data-testid={`dc-layout-row-${where}-${k}`} className="contents">
        <span role="rowheader" className="col-span-4 mt-1 text-text">{label}</span>
        {(['count', 'mva', 'lv_kv', 'z_pct'] as const).map(f => (
          <input key={f} role="cell" aria-label={`${label} ${COL[f]}`} data-testid={`dc-layout-${where}-${k}-${f}`}
            className={`${INPUT} w-full min-w-0 text-right font-mono tabular-nums`} inputMode="decimal" disabled={readOnly}
            placeholder={f === 'count' && sized ? String(sized.count) : undefined}
            value={c[f]} onChange={e => setRow(where, k, f, e.target.value)} />
        ))}
      </div>
    )
  }

  return (
    <div data-anchor={DC_LAYOUT_ANCHOR} data-testid="dc-layout-fields" className="mt-3 flex flex-col gap-1 text-xs">
      <span className="font-semibold text-text">Campus layout</span>
      {/* Issue 12: the layout's source in words, as the cards say it (UX 52 6). */}
      <p className="text-muted" data-testid="dc-layout-source">Source: {on ? LAYOUT_SOURCE.entered : LAYOUT_SOURCE.template}</p>
      {!on ? (
        <>
          <p className="text-muted">The campus is one block. As deployment units, each unit hangs on its own feeder with one transformer group per load class.</p>
          <div className="flex flex-wrap items-center gap-2">
            <Btn variant="primary" disabled={readOnly || save.isPending} data-testid="dc-layout-turn-on"
              onClick={() => saveLayout({})}>
              Model the campus as deployment units
            </Btn>
            <span className="text-muted">{suggestionHint(itMw)}</span>
          </div>
        </>
      ) : (
        <>
          <label className="flex items-center gap-2">
            <span className="w-36 text-muted">Deployment units (DU)</span>
            <input aria-label="Deployment units (DU)" data-testid="dc-layout-du" className={`${INPUT} w-16 text-right font-mono tabular-nums`}
              inputMode="numeric" disabled={readOnly} placeholder={resolved ? String(resolved.du_count) : undefined}
              value={d.du_count} onChange={e => setDraft({ ...d, du_count: e.target.value })} />
          </label>
          <p data-testid="dc-layout-du-hint" className="text-muted">
            {suggestionHint(itMw, draftBasis(d))}{d.du_count.trim() === '' ? ' Left blank, it is derived from the IT load.' : ''}
          </p>
          <div role="table" aria-label="Transformer classes" data-testid="dc-layout-classes"
            className="grid w-full grid-cols-4 items-end gap-x-1 gap-y-0.5">
            <div role="row" className="contents">
              {(['count', 'mva', 'lv_kv', 'z_pct'] as const).map(f => (
                <span key={f} role="columnheader" className="text-right leading-tight text-muted">{COL[f]}</span>
              ))}
            </div>
            {Object.entries(d.du).map(([k, c]) => row('du', k, c as ClassDraft))}
            {Object.entries(d.core).map(([k, c]) => row('core', k, c as ClassDraft))}
          </div>
          <p className="text-muted">A blank transformer count is sized from the load; the greyed number is the current size.</p>
          {([['core_share', 'Core share (%)'], ['chiller_share', 'Chillers share (%)'], ['mech_share', 'Mechanical share (%)'], ['feeder_km', 'Feeder length (km)']] as const).map(([k, label]) => (
            <label key={k} className="flex items-center gap-2">
              <span className="w-36 text-muted">{label}</span>
              <input aria-label={label} data-testid={`dc-layout-${k}`} className={`${INPUT} w-16 text-right font-mono tabular-nums`}
                inputMode="decimal" disabled={readOnly} value={d[k]} onChange={e => setDraft({ ...d, [k]: e.target.value })} />
            </label>
          ))}
          {errors.length > 0 && (
            <p role="alert" data-testid="dc-layout-invalid" className="text-red-600">{errors.join(' ')}</p>
          )}
          <div className="flex items-center gap-2">
            <Btn variant="primary" data-testid="dc-layout-save"
              disabled={readOnly || save.isPending || !draft || errors.length > 0}
              onClick={() => saveLayout(layoutBody(d))}>
              Save layout
            </Btn>
            <Btn data-testid="dc-layout-remove" disabled={readOnly || save.isPending} onClick={() => setConfirm(true)}>
              Remove layout
            </Btn>
          </div>
        </>
      )}
      {!readOnly && <p data-testid="dc-layout-save-note" className="text-muted">{SAVE_NOTE}</p>}
      {refusal && <p role="alert" data-testid="dc-layout-refusal" className="text-red-600">{refusal}</p>}
      <ConfirmDialog open={confirm} title={REMOVE_TITLE} message={REMOVE_WORDS} confirmLabel="Remove" danger
        pending={save.isPending} onConfirm={() => saveLayout(null)} onCancel={() => setConfirm(false)} />
    </div>
  )
}

const COL: Record<keyof ClassDraft, string> = {
  count: 'Transformers', mva: 'MVA', lv_kv: 'LV kV', z_pct: 'Impedance (%Z)',
}

/** The Guided line in section 4: read-only, with the one way to edit it (UX (49) S4 Q1). */
export function DcLayoutSummary({ origin = 'Loads & demand' }: { origin?: string }) {
  const project = useUIStore(s => s.currentProject)
  const { spec, resolved, dc } = useDcLayout(project)
  if (!project || !dc) return null
  return (
    <div data-testid="dc-layout-summary" className="flex items-center gap-2 text-[11.5px]">
      <span className="text-muted">Campus layout:</span>
      <span className="text-text">{spec ? summaryWords(spec, resolved) : 'one block (not modelled as deployment units)'}</span>
      <button type="button" data-testid="dc-layout-edit-expert" onClick={() => openDcLayoutInExpert(origin)}
        className="whitespace-nowrap text-[11px] text-link underline underline-offset-2">
        Edit in Expert ›
      </button>
    </div>
  )
}

