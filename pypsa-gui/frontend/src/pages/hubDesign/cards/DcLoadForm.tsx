// The data-centre create form (DC 22): under the eh_datacenter and
// eh_datacenter_staged tiles, in the Guided Start card and the Expert wizard
// alike, so a data-centre project is created with a `dc_load` spec and the
// Backup and Power architecture sections show on it. Every field starts at the
// example's default, so Create works unedited. A refusal (422 dc_load_invalid)
// sits beside its field and opens with the field label.
import { useState } from 'react'
import { useUIStore } from '../../../store/uiStore'
import { dcLoadRefusal, type TemplateCreate } from '../../../hooks/useCreateFromTemplate'
import {
  DC_DEFAULTS, 
  derivedMw, computeMismatch, racksMw, racksMismatch, itWord, dcFieldOf, dcLoadBody, DC_TEMPLATE_FIELDS, emptyAmbient, dcRefusalText, initialDcDraft, validateDc,
  type DcDraft, type DcField,
} from '../dcLoadForm'
import { emptyLocation, locationOf, validateLocation, writeCreatedLocation, type LocationDraft } from '../siteLocation'
import { SiteLocationFields, showLocationSaveFailure } from './SiteLocationFields'
import { CLASS_LABEL, LAYOUT_DEFAULTS, suggestDuCount, suggestionHint, type DuClass } from '../dcLayout'

interface CreateMutation {
  mutate: (arg: TemplateCreate, opts?: { onError?: (e: unknown) => void }) => void
  isPending: boolean
}

const INPUT = 'rounded border border-border bg-bg px-1.5 py-0.5 text-[12px] tabular-nums'

export function DcLoadForm({ templateId, templateName, create, disabledReason, onCancel }: {
  templateId: string
  templateName: string
  create: CreateMutation
  disabledReason: string | null
  onCancel: () => void
}) {
  const viewerReadOnly = useUIStore(s => s.readOnly && s.readOnlyReason === 'viewer')
  const staged = templateId === 'eh_datacenter_staged'
  const [draft, setDraft] = useState<DcDraft>(() => initialDcDraft(staged))
  const [server, setServer] = useState<{ field: DcField | null; text: string } | null>(null)
  const [computeOpen, setComputeOpen] = useState(false)
  const [racksOpen, setRacksOpen] = useState(false)
  const [layoutOpen, setLayoutOpen] = useState(false)
  // Guided shows the class table's ratings only; Expert adds LV kV and impedance (UX (49) S4 3).
  const expert = useUIStore(s => s.uiMode === 'expert')
  const [loc, setLoc] = useState<LocationDraft>(emptyLocation)
  const lat = locationOf(loc)?.lat ?? null
  const locErrors = validateLocation(loc)
  const local = validateDc(draft, templateId)
  const errors: Partial<Record<DcField, string>> = { ...local }
  if (server?.field && !errors[server.field]) errors[server.field] = server.text
  const nErrors = Object.keys(errors).length + Object.keys(locErrors).length
  const set = <K extends keyof DcDraft>(k: K, v: DcDraft[K]) => {
    const touched = (DC_TEMPLATE_FIELDS as string[]).includes(k) ? { ...draft.touched, [k]: true } : draft.touched
    setDraft({ ...draft, [k]: v, touched }); setServer(null)
  }

  const saveLocation = (project: string) => writeCreatedLocation(project, loc).then(m => { if (m) showLocationSaveFailure(m) })
  const submit = () => {
    if (nErrors || disabledReason) return
    create.mutate({ templateId, params: dcLoadBody(draft, templateId, { lat, ambient: emptyAmbient() }), afterCreate: saveLocation }, {
      onError: (e: unknown) => {
        const r = dcLoadRefusal(e)
        if (!r) return
        const field = dcFieldOf(r.field)
        setServer({ field, text: dcRefusalText(field, r.message) })
      },
    })
  }
  const err = (f: DcField) => errors[f]
    ? <p role="alert" data-testid={`dc-form-error-${f}`} className="text-[11px] text-danger">{errors[f]}</p> : null

  const note = (f: DcField) => errors[f]
    ? <p role="status" data-testid={`dc-form-error-${f}`} className="text-[11px] text-danger">{errors[f]}</p> : null
  const typedMw = (i: number) => staged ? DC_DEFAULTS.phases[i].mw : Number(draft.it_load)
  const phaseName = (i: number) => staged ? `${DC_DEFAULTS.phases[i].year}` : `${DC_DEFAULTS.singleYear}`
  const setCount = (i: number, v: string) => set('compute', { ...draft.compute, counts: draft.compute.counts.map((c, j) => j === i ? v : c) })
  const setRack = (i: number, k: keyof DcDraft['racks'][number], v: string) =>
    set('racks', draft.racks.map((r, j) => j === i ? { ...r, [k]: v } : r))
  // The layout is sized on the build-out IT load (owner C5): the largest phase.
  const buildOutMw = staged ? Math.max(...DC_DEFAULTS.phases.map(p => p.mw)) : Number(draft.it_load)
  const suggested = suggestDuCount(buildOutMw)
  const layoutRows: [string, string, { mva: number; lv_kv: number; z_pct: number }][] = [
    ...Object.entries(LAYOUT_DEFAULTS.classes).map(([k, c]) => [k, CLASS_LABEL[k as DuClass], c] as [string, string, typeof c]),
    ...Object.entries(LAYOUT_DEFAULTS.core_classes).map(([k, c]) => [`core-${k}`, `${CLASS_LABEL[k as DuClass]} (core unit)`, c!] as [string, string, NonNullable<typeof c>]),
  ]

  return (
    <form data-testid="dc-load-form" aria-label={`${templateName} setup`}
      onSubmit={e => { e.preventDefault(); submit() }}
      className="flex flex-col gap-3 rounded-lg border border-accent/40 p-3 text-[12px]">
      <p className="text-muted">
        Set up the {templateName}. It is created with the example’s own defaults, so you can create it as it is.
      </p>

      <p data-testid="dc-form-after-create" className="text-muted">
        The IT load, workload, PUE, critical share and ambient come with the example’s defaults, marked Assumed. Change them in the
        Data centre card under Loads & demand once the project exists; backup and power architecture are in Backup & power.
      </p>


      <details className="text-[11px]" data-testid="dc-form-compute" open={computeOpen || !!errors.compute || undefined}
        onToggle={e => setComputeOpen(e.currentTarget.open)}>
        <summary className="cursor-pointer list-none text-muted [&::-webkit-details-marker]:hidden">{computeOpen || errors.compute ? '▾' : '▸'} Derive IT from compute (optional)</summary>
        <div className="mt-1 flex flex-col gap-1">
          <p className="text-muted">The {itWord(staged).noun} IT load always wins. Compute is shown beside it and changes nothing in the model.</p>
          <div className="flex flex-wrap gap-3">
            <label className="flex flex-col gap-1 font-semibold text-text">kW per accelerator (host share included)
              <input data-testid="dc-form-compute-kw" type="number" step="any" className={`${INPUT} w-24`}
                value={draft.compute.kw} onChange={e => set('compute', { ...draft.compute, kw: e.target.value })} />
            </label>
            <label className="flex flex-col gap-1 font-semibold text-text">Utilisation (0 to 1)
              <input data-testid="dc-form-compute-util" type="number" step="any" className={`${INPUT} w-24`}
                value={draft.compute.util} onChange={e => set('compute', { ...draft.compute, util: e.target.value })} />
            </label>
          </div>
          {draft.compute.counts.map((c, i) => {
            const derived = derivedMw(draft.compute, i)
            const mismatch = computeMismatch(derived, typedMw(i), staged)
            return (
              <div key={i} data-testid={`dc-form-compute-phase-${i}`} className="flex flex-wrap items-center gap-2">
                <label className="flex items-center gap-1.5 font-semibold text-text">Accelerators from {phaseName(i)}
                  <input data-testid={`dc-form-compute-count-${i}`} type="number" step="any" className={`${INPUT} w-28`}
                    value={c} onChange={e => setCount(i, e.target.value)} />
                </label>
                <span data-testid={`dc-form-compute-derived-${i}`} className="text-muted">
                  derived {Number.isFinite(derived) ? derived.toFixed(1) : '–'} MW IT · {itWord(staged).noun} {typedMw(i).toFixed(1)} MW IT ({itWord(staged).wins})
                </span>
                {mismatch && <span data-testid={`dc-form-compute-mismatch-${i}`} className="text-warn">{mismatch}</span>}
              </div>
            )
          })}
          {note('compute')}
        </div>
      </details>

      <details className="text-[11px]" data-testid="dc-form-racks" open={racksOpen || !!errors.racks || undefined}
        onToggle={e => setRacksOpen(e.currentTarget.open)}>
        <summary className="cursor-pointer list-none text-muted [&::-webkit-details-marker]:hidden">{racksOpen || errors.racks ? '▾' : '▸'} Halls, PDUs and racks (optional)</summary>
        <div className="mt-1 flex flex-col gap-1">
          <p className="text-muted">The breakdown never replaces the {itWord(staged).noun} IT load: it is shown beside it and adds no bus to the model.</p>
          {draft.racks.map((r, i) => {
            const derived = racksMw(r)
            const mismatch = racksMismatch(derived, typedMw(i), staged)
            return (
              <div key={i} data-testid={`dc-form-racks-phase-${i}`} className="flex flex-wrap items-end gap-2">
                <span className="font-semibold text-text">{phaseName(i)}</span>
                {([['halls', 'Halls'], ['pdus', 'PDUs per hall'], ['racks', 'Racks per PDU'], ['kw', 'kW per rack']] as const).map(([k, label]) => (
                  <label key={k} className="flex flex-col gap-1 font-semibold text-text">{label}
                    <input data-testid={`dc-form-racks-${k}-${i}`} type="number" step="any" className={`${INPUT} w-24`}
                      value={r[k]} onChange={e => setRack(i, k, e.target.value)} />
                  </label>
                ))}
                <span data-testid={`dc-form-racks-derived-${i}`} className="text-muted">
                  {Number.isFinite(derived) ? `${derived.toFixed(1)} MW IT` : 'no MW until all four are filled'} · {itWord(staged).noun} {typedMw(i).toFixed(1)} MW IT ({itWord(staged).wins})
                </span>
                {mismatch && <span data-testid={`dc-form-racks-mismatch-${i}`} className="text-muted">{mismatch}</span>}
              </div>
            )
          })}
          {note('racks')}
        </div>
      </details>

      <details className="text-[11px]" data-testid="dc-form-layout-section" open={layoutOpen || !!errors.layout || undefined}
        onToggle={e => setLayoutOpen(e.currentTarget.open)}>
        <summary className="cursor-pointer list-none text-muted [&::-webkit-details-marker]:hidden">{layoutOpen || errors.layout ? '▾' : '▸'} Campus layout (optional)</summary>
        <div className="mt-1 flex flex-col gap-1">
          <label className="inline-flex items-center gap-1.5 font-semibold text-text">
            <input type="checkbox" data-testid="dc-form-layout" checked={draft.layout.on}
              onChange={e => set('layout', { ...draft.layout, on: e.target.checked })} />
            Model the campus as deployment units
          </label>
          <p className="text-muted">Each unit hangs on its own medium-voltage feeder, with one transformer group per load class. The energy model is unchanged; the electrical studies and the equipment schedule see each unit.</p>
          {draft.layout.on && (
            <>
              <label htmlFor="dc-form-layout-du" className="font-semibold text-text">Deployment units (DU)</label>
              <input id="dc-form-layout-du" data-testid="dc-form-layout-du" type="number" min={1} step={1} className={`${INPUT} w-24`}
                placeholder={suggested === null ? '' : String(suggested)} value={draft.layout.du}
                onChange={e => set('layout', { ...draft.layout, du: e.target.value })}
                aria-invalid={!!errors.layout} aria-describedby="dc-form-layout-hint" />
              <p id="dc-form-layout-hint" data-testid="dc-form-layout-hint" className="text-muted">
                {suggestionHint(buildOutMw)}{draft.layout.du.trim() === '' ? ' Left blank, it is derived at create.' : ''}
              </p>
              <table data-testid="dc-form-layout-classes" className="mt-1 w-max border-collapse text-[11px]">
                <thead>
                  <tr className="text-left text-muted">
                    <th className="pr-3 font-normal">Class</th>
                    <th className="pr-3 font-normal">Transformers</th>
                    <th className="pr-3 text-right font-normal">MVA</th>
                    {expert && <th className="pr-3 text-right font-normal">LV kV</th>}
                    {expert && <th className="pr-3 text-right font-normal">Impedance (%Z)</th>}
                  </tr>
                </thead>
                <tbody>
                  {layoutRows.map(([k, label, c]) => (
                    <tr key={k} data-testid={`dc-form-layout-row-${k}`}>
                      <td className="pr-3 text-text">{label}</td>
                      <td className="pr-3 text-muted">sized at create</td>
                      <td className="pr-3 text-right font-mono tabular-nums">{c.mva}</td>
                      {expert && <td className="pr-3 text-right font-mono tabular-nums">{c.lv_kv}</td>}
                      {expert && <td className="pr-3 text-right font-mono tabular-nums">{c.z_pct}</td>}
                    </tr>
                  ))}
                </tbody>
              </table>
              <p className="text-muted">Ratings are assumed defaults. After create, edit them in Expert under the IT load’s Data-centre set-up.</p>
            </>
          )}
          {err('layout')}
        </div>
      </details>

      <SiteLocationFields value={loc} errors={locErrors} onChange={setLoc} />

      {server && !server.field && (
        <p role="alert" data-testid="dc-form-error-other" className="text-[11px] text-danger">{server.text}</p>
      )}
      {disabledReason && <p data-testid="dc-form-disabled-reason" className="text-[11px] text-warn">{disabledReason}</p>}
      <div className="flex items-center gap-2">
        <button type="submit" data-testid="dc-form-create" disabled={create.isPending || !!disabledReason || nErrors > 0 || viewerReadOnly}
          className="rounded bg-accent px-3 py-1.5 text-[12px] font-semibold text-white disabled:opacity-50">
          {create.isPending ? 'Creating…' : 'Create project'}
        </button>
        <button type="button" onClick={onCancel}
          className="rounded border border-border px-3 py-1.5 text-[12px] text-text hover:border-accent">Cancel</button>
        {nErrors > 0 && (
          <span className="text-[11px] text-muted">{nErrors} {nErrors === 1 ? 'field needs' : 'fields need'} attention</span>
        )}
      </div>
    </form>
  )
}
