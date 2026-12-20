/** Expert's load profile settings (study-chain 06b PR2b): the sub-second load and smoothing settings the project
 *  stores. GET/PUT .../dc-load/hires-settings. A save names the `revision` it read (`base`), marks the stored run
 *  out of date and so reads "Out of date…" with "Run again" next. A stored block that no longer validates shows
 *  as stored (`stored`), never as the defaults, with the fields that fail marked. */
import { useEffect, useMemo, useState, type ReactNode } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { campusApi, type DcHiresSettings, type SettingBounds } from '../../../api/campusElectrical'
import { AssumedChip } from '../../../components/AssumedChip'
import { errorKind } from '../../../api/profiles'
import { nk } from '../../../utils/queryKeys'
import {
  FILTER_OPTION_WORDS, LOAD_FIELD_LABELS, SAVE_INVALID_FIELD, SAVE_INVALID_OTHER, SAVE_REFUSALS, SAVE_REFUSAL_OTHER,
  SETTINGS_ASSUMED_NOTE, SETTINGS_NOT_STORED, SETTINGS_UNSAVED, smoothingLabel, SETTINGS_HINT, SETTINGS_INVALID_NOTE, SETTINGS_RELOAD, SETTINGS_RESET,
  SETTINGS_SAVE, SETTINGS_SAVED, SHAPING_TOGGLE_HINT, SETTINGS_SAVING, SETTINGS_TITLE, SETTINGS_UNREADABLE,
} from '../loadSmoothingWords'

type Group = 'load' | 'smoothing'
type Values = Record<string, string>
const INTEGER_KEYS = new Set(['seed', 'n_windows'])
const id = (g: Group, k: string) => `${g}.${k}`

const text = (v: unknown) => (v == null ? '' : String(v))

/** The fields' keys in the order the form lists them: the seed first (it has no default), then the defaults'. */
function keysOf(d: DcHiresSettings): Record<Group, string[]> {
  return { load: ['seed', ...Object.keys(d.defaults.load)], smoothing: Object.keys(d.defaults.smoothing) }
}

/** What the form starts from: the effective settings, or while the stored block is invalid, the block as stored.
 *  A key the stored block omits reads as its default (what the server would use), listed in `omitted` so the form
 *  says it is not stored; the seed has no default and stays empty. */
function startValues(d: DcHiresSettings): { values: Values; omitted: Set<string> } {
  const src = d.stored_invalid ? d.stored : { load: d.load, smoothing: d.smoothing }
  const values: Values = {}
  const omitted = new Set<string>()
  for (const g of ['load', 'smoothing'] as const) {
    for (const k of keysOf(d)[g]) {
      const own = src?.[g]?.[k]
      if (own === undefined && d.stored_invalid && k in d.defaults[g]) {
        values[id(g, k)] = text((d.defaults[g] as Record<string, unknown>)[k])
        omitted.add(id(g, k))
      } else values[id(g, k)] = text(own)
    }
  }
  return { values, omitted }
}

function defaultValues(d: DcHiresSettings, current: Values): Values {
  const out: Values = { ...current }
  for (const g of ['load', 'smoothing'] as const) {
    for (const k of Object.keys(d.defaults[g])) out[id(g, k)] = text((d.defaults[g] as Record<string, unknown>)[k])
  }
  return out
}

/** A client check against the bounds the server states; the server stays the judge (it also checks the pairs). */
function fieldError(g: Group, k: string, raw: string, b: SettingBounds | undefined): boolean {
  const s = raw.trim()
  if (b?.boolean) return s !== 'true' && s !== 'false'
  if (s === '') return !(b?.nullable)
  if (b?.enum) return !b.enum.includes(s)
  const n = Number(s)
  if (!Number.isFinite(n) || (INTEGER_KEYS.has(k) && !Number.isInteger(n))) return true
  if (b?.minimum != null && n < b.minimum) return true
  if (b?.exclusiveMinimum != null && n <= b.exclusiveMinimum) return true
  if (b?.maximum != null && n > b.maximum) return true
  if (b?.exclusiveMaximum != null && n >= b.exclusiveMaximum) return true
  return false
}

export function boundsHint(b: Partial<SettingBounds> | undefined): string {
  if (!b || b.enum) return ''
  const lo = b.minimum, xlo = b.exclusiveMinimum, hi = b.maximum, xhi = b.exclusiveMaximum
  if (lo != null && hi != null) return `${lo} to ${hi}`
  if (lo != null && xhi != null) return `${lo} to below ${xhi}`
  if (xlo != null && hi != null) return `above ${xlo}, up to ${hi}`
  if (xlo != null && xhi != null) return `above ${xlo}, below ${xhi}`
  if (lo != null) return `${lo} or more`
  if (xlo != null) return `above ${xlo}`
  if (hi != null) return `up to ${hi}`
  return xhi != null ? `below ${xhi}` : ''
}

/** Why a value is refused, in words under its field: "Between 0 and 1.", "Above 0 and at most 25." */
function reasonText(k: string, b: SettingBounds | undefined): string {
  if (b?.enum) return 'Choose one of the options.'
  const lead = INTEGER_KEYS.has(k) ? 'Enter a whole number' : 'Enter a number'
  const lo = b?.minimum != null ? ['at least', b.minimum] : b?.exclusiveMinimum != null ? ['above', b.exclusiveMinimum] : null
  const hi = b?.maximum != null ? ['at most', b.maximum] : b?.exclusiveMaximum != null ? ['below', b.exclusiveMaximum] : null
  if (b?.minimum != null && b?.maximum != null) return `${lead} between ${b.minimum} and ${b.maximum}.`
  const parts = [lo, hi].filter(Boolean).map(x => `${x![0]} ${x![1]}`)
  return parts.length ? `${lead}, ${parts.join(' and ')}.` : `${lead}.`
}

function Field({ g, k, label, value, bounds, invalid, after, onChange }: {
  g: Group; k: string; label: string; value: string; bounds?: SettingBounds; invalid: boolean; after?: ReactNode; onChange: (v: string) => void
}) {
  const fid = `load-settings-${g}-${k}`
  const hint = boundsHint(bounds)
  const cls = `rounded border bg-bg px-1.5 py-0.5 text-[11px] text-text ${invalid ? 'border-danger' : 'border-border'}`
  return (
    <div className="contents">
      <label htmlFor={fid} className="text-muted">{label}</label>
      <div className="flex flex-col gap-0.5">
       <div className="flex items-center gap-2">
        {bounds?.boolean ? (
          <input id={fid} data-testid={fid} type="checkbox" checked={value === 'true'} aria-invalid={invalid}
            onChange={e => onChange(e.target.checked ? 'true' : 'false')} />
        ) : bounds?.enum ? (
          <select id={fid} data-testid={fid} value={value} aria-invalid={invalid} onChange={e => onChange(e.target.value)} className={cls}>
            {bounds.nullable ? <option value="">from the unit</option> : value === '' && <option value="" disabled>Choose…</option>}
            {value !== '' && !bounds.enum.includes(value) && <option value={value} disabled>{value}</option>}
            {bounds.enum.map(o => <option key={o} value={o}>{FILTER_OPTION_WORDS[o] ?? o}</option>)}
          </select>
        ) : (
          <input id={fid} data-testid={fid} type="text" inputMode="decimal" value={value} aria-invalid={invalid}
            placeholder={bounds?.nullable ? 'from the unit' : undefined} onChange={e => onChange(e.target.value)}
            className={`w-28 text-right font-mono tabular-nums ${cls}`} />
        )}
        {hint && <span className="text-[10px] text-muted">{hint}</span>}
        {bounds?.boolean && <span className="text-[10px] text-muted">{SHAPING_TOGGLE_HINT}</span>}
        {after}
       </div>
       {invalid && <span data-testid={`${fid}-reason`} className="text-[10px] text-danger">{reasonText(k, bounds)}</span>}
      </div>
    </div>
  )
}

export function LoadSettingsForm({ project }: { project: string }) {
  const qc = useQueryClient()
  const key = nk(project, 'results', 'dc_hires_settings')
  const q = useQuery({ queryKey: key, queryFn: () => campusApi.getDcHiresSettings(project), retry: false })
  const d = q.data
  const [values, setValues] = useState<Values>({})
  const [serverField, setServerField] = useState<string | null>(null)
  const begin = useMemo(() => (d ? startValues(d) : null), [project, d?.revision, d?.stored_invalid]) // eslint-disable-line react-hooks/exhaustive-deps
  const start = begin?.values ?? null
  useEffect(() => { if (start) { setValues(start); setServerField(null) } }, [start])
  const m = useMutation({
    mutationFn: (body: Parameters<typeof campusApi.saveDcHiresSettings>[1]) => campusApi.saveDcHiresSettings(project, body),
    onSuccess: out => {
      qc.setQueryData(key, out)
      qc.invalidateQueries({ queryKey: nk(project, 'results', 'dc_load_smoothing') })
    },
    onError: err => {
      const f = (err as { response?: { data?: { detail?: { field?: unknown } } } })?.response?.data?.detail?.field
      setServerField(typeof f === 'string' ? f : null)
    },
  })
  const { reset: resetSave } = m
  useEffect(() => { resetSave() }, [project, resetSave])
  if (q.isError) return <p data-testid="load-settings-unavailable" className="text-xs text-muted">{SETTINGS_UNREADABLE}</p>
  if (!d || !d.defaults || !d.bounds) return null

  const keys = keysOf(d)
  // DC 08: the shaping toggle is listed only when the grid study gives torsional bands (without them it changes
  // nothing); a save still sends its value, so a stored "off" is kept.
  const listed = (g: Group) => keys[g].filter(k => d.torsional_bands || k !== 'torsional_shaping')
  const labelOf = (g: Group, k: string) => g === 'load' ? LOAD_FIELD_LABELS[k] ?? k.replace(/_/g, ' ') : smoothingLabel(k)
  const bad = (g: Group, k: string) => fieldError(g, k, values[id(g, k)] ?? '', d.bounds[g][k])
  const anyBad = (['load', 'smoothing'] as const).some(g => keys[g].some(k => bad(g, k)))
  const dirty = !!start && Object.keys(start).some(k => (values[k] ?? '') !== start[k])
  const serverBad = (g: Group, k: string) => serverField != null && (serverField === id(g, k) || serverField === k)

  const edit = (g: Group, k: string, v: string) => { setValues(p => ({ ...p, [id(g, k)]: v })); setServerField(null); resetSave() }
  const save = () => {
    const body: Parameters<typeof campusApi.saveDcHiresSettings>[1] = { base: d.revision, load: {}, smoothing: {} }
    for (const g of ['load', 'smoothing'] as const) {
      for (const k of keys[g]) {
        const s = (values[id(g, k)] ?? '').trim()
        const b = d.bounds[g][k]
        const v = s === '' ? null : b?.boolean ? s === 'true' : b?.enum ? s : Number(s)
        ;(body[g] as Record<string, number | string | boolean | null>)[k] = v
      }
    }
    m.mutate(body)
  }

  const kind = m.isError ? errorKind(m.error) : null
  const invalidField = serverField ? serverField.split('.').pop() ?? '' : ''
  const invalidLabel = (['load', 'smoothing'] as const).map(g => (keys[g].includes(invalidField) ? labelOf(g, invalidField) : null)).find(Boolean)
  const refusal = !m.isError ? null
    : kind === 'dc_hires_settings_invalid' ? (invalidLabel ? SAVE_INVALID_FIELD(invalidLabel) : SAVE_INVALID_OTHER)
    : (kind && SAVE_REFUSALS[kind]) || SAVE_REFUSAL_OTHER
  const status = m.isPending ? SETTINGS_SAVING : refusal ?? (dirty ? SETTINGS_UNSAVED : m.isSuccess ? SETTINGS_SAVED : '')

  return (
    <div data-testid="load-settings" className="flex flex-col gap-2 border-b border-border pb-3">
      <p className="font-medium text-text">{SETTINGS_TITLE}</p>
      <p className="text-[11px] text-muted">{SETTINGS_HINT}</p>
      {d.stored_invalid && <p data-testid="load-settings-invalid-note" className="text-[11px] text-danger">{SETTINGS_INVALID_NOTE}</p>}
      {d.assumed && <p data-testid="load-settings-assumed" className="text-[11px] text-muted">{SETTINGS_ASSUMED_NOTE}</p>}
      {(['load', 'smoothing'] as const).map(g => (
        <div key={g} className="grid grid-cols-[minmax(0,14rem)_1fr] items-center gap-x-3 gap-y-1 text-[11px]">
          {listed(g).map(k => (
            <Field key={k} g={g} k={k} label={labelOf(g, k)} value={values[id(g, k)] ?? ''} bounds={d.bounds[g][k]}
              invalid={bad(g, k) || serverBad(g, k)} after={g === 'load' && k === 'seed' && d.assumed && !dirty ? <AssumedChip bare testId="load-settings-seed-assumed" />
        : begin?.omitted.has(id(g, k)) && values[id(g, k)] === start?.[id(g, k)] ? <span data-testid={`load-settings-${g}-${k}-omitted`} className="text-[10px] text-muted">{SETTINGS_NOT_STORED}</span> : undefined} onChange={v => edit(g, k, v)} />
          ))}
        </div>
      ))}
      <div className="flex flex-wrap items-center gap-3">
        <button type="button" data-testid="load-settings-save" onClick={save} disabled={m.isPending || anyBad || (!dirty && !d.assumed && !d.stored_invalid)}
          className="rounded bg-accent px-3 py-1 text-[11px] font-semibold text-white disabled:opacity-50">
          {m.isPending ? SETTINGS_SAVING : SETTINGS_SAVE}
        </button>
        <button type="button" data-testid="load-settings-reset" onClick={() => setValues(defaultValues(d, values))}
          className="rounded border border-border px-2.5 py-1 text-[11px] text-muted hover:border-accent hover:text-accent">
          {SETTINGS_RESET}
        </button>
      </div>
      <span role="status" data-testid="load-settings-status" className={`text-[11px] ${refusal ? 'text-danger' : 'text-muted'}`}>{status}
        {kind === 'dc_hires_settings_changed' && (
          <>{' '}<button type="button" data-testid="load-settings-reload" onClick={() => { resetSave(); void q.refetch() }}
            className="text-link underline">{SETTINGS_RELOAD}</button></>
        )}
      </span>
    </div>
  )
}
