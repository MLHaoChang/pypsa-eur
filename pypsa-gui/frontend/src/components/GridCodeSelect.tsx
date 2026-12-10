import { useEffect, useRef, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  campusApi, errorText, GRID_CODE_SETTING_KEY, type GridCodeSetting,
} from '../api/campusElectrical'
import { GRID_COMPLIANCE_KEY, gridComplianceApi } from '../api/gridCompliance'
import { Field } from './PageKit'

const INPUT = 'px-2.5 py-1.5 text-sm border border-border rounded focus:outline-none focus:border-accent focus:ring-1 focus:ring-accent/20'

/** The grid-codes listing's query key; equal to `GRID_CODES_KEY` in CampusGridCodeSection, so both share one cache entry. */
const CODES_KEY = (name: string) => ['campusElectrical', 'gridCodes', name] as const

// "Change the grid code ›" asks for the select; whichever instance is (or next becomes) usable takes it.
let focusPending = false
const focusListeners = new Set<() => void>()

/** Scroll to the project's grid code select and focus it, now if it is on screen, else once it is. */
export function focusGridCodeSelect(): void {
  focusPending = true
  focusListeners.forEach(f => f())
}

/** The records a switch away from SAGC/TRGC keeps, said at the select and in the hidden chain's section. */
export function keptLine(n: number): string {
  return n === 1
    ? '1 deliverable recorded is kept. It shows again if you switch back.'
    : `${n} deliverables recorded are kept. They show again if you switch back.`
}

/** Where the grid code came from, in words (UX GO condition 2). */
export function gridCodeSourceLine(s: Pick<GridCodeSetting, 'source' | 'title' | 'missing' | 'unreadable'>): string {
  if (s.unreadable) return s.unreadable
  if (s.source === 'set') return s.missing ? 'Set for this project, but no longer found' : 'Set for this project'
  if (s.source === 'last_run') return 'Taken from the last study run'
  return `Default: ${s.title ?? ''}`
}

/** What the picked profile's limits rest on, when not the code itself: shipped profiles say it in their
 *  title (the closed select clips it), a published one by its unconfirmed limits. Null for a plain code. */
export function limitsTag(title: string | null, unconfirmed = false): string | null {
  if (unconfirmed) return 'limits unconfirmed'
  if (!title || !/assumed/i.test(title)) return null
  const tail = title.split(', ').at(-1) ?? ''
  return tail !== title && /assumed/i.test(tail) ? tail : 'limits assumed'
}

/** The project's grid code (GRID-04), one control for Guided Connection and Expert "Grid code and PCC".
 *  It writes the project setting at once; the study run, the scorecard and the TRGC chain all read it. */
export function GridCodeSelect({ name }: { name: string }) {
  const qc = useQueryClient()
  const setting = useQuery({ queryKey: GRID_CODE_SETTING_KEY(name), queryFn: () => campusApi.gridCodeSetting(name), retry: false })
  const codes = useQuery({ queryKey: CODES_KEY(name), queryFn: () => campusApi.gridCodes(name), retry: false })
  const tracker = useQuery({ queryKey: GRID_COMPLIANCE_KEY(name), queryFn: () => gridComplianceApi.state(name), retry: false })
  // Set when this control moved the project off SAGC/TRGC while records exist (UX GO condition 3).
  const [keptNotice, setKeptNotice] = useState<number | null>(null)
  const selectRef = useRef<HTMLSelectElement>(null)
  const disabled = !setting.data || !codes.data
  useEffect(() => {
    const take = () => {
      const el = selectRef.current
      if (!focusPending || !el || el.disabled) return
      focusPending = false
      el.scrollIntoView?.({ block: 'center' })
      el.focus()
    }
    focusListeners.add(take)
    take()
    return () => { focusListeners.delete(take) }
  }, [disabled])

  const save = useMutation({
    mutationFn: (profile: string) => campusApi.setGridCodeSetting(name, profile),
    onSuccess: next => {
      const before = setting.data
      const kept = tracker.data?.kept ?? 0
      setKeptNotice(before?.trgc && !next.trgc && kept > 0 ? kept : null)
      qc.setQueryData(GRID_CODE_SETTING_KEY(name), next)
      // the run's staleness, the scorecard and the tracker all follow the grid code
      void qc.invalidateQueries({ queryKey: ['campusElectrical'] })
      void qc.invalidateQueries({ queryKey: GRID_COMPLIANCE_KEY(name) })
    },
  })

  // 409: not a hub project, so there is no grid-code study to hold to a code
  const notHub = [setting.error, codes.error].some(e => (e as { response?: { status?: number } } | null)?.response?.status === 409)
  if (notHub) return null
  const titles: [string, string][] = [
    ...Object.entries(codes.data?.shipped ?? {}),
    ...(codes.data?.published ?? []).map(p => [p.id, p.unconfirmed.length > 0 ? `${p.title} (unconfirmed limits)` : p.title] as [string, string]),
  ]
  const s = setting.data
  const value = s?.id ?? ''
  const known = titles.some(([id]) => id === value)
  const tag = s ? limitsTag(s.title, (codes.data?.published ?? []).some(p => p.id === s.id && p.unconfirmed.length > 0)) : null

  return (
    <Field label="Grid code">
      <span className="flex flex-col gap-1">
        <select ref={selectRef} aria-label="Grid code" className={`${INPUT} w-[320px]`} value={value}
                disabled={!s || !codes.data || save.isPending}
                onChange={e => e.target.value && save.mutate(e.target.value)}>
          {!known && <option value={value} disabled>{s?.id ? `${s.id} (not found)` : 'Choose a grid code'}</option>}
          {titles.map(([id, title]) => <option key={id} value={id}>{title}</option>)}
        </select>
        {s && (
          <span data-testid="grid-code-source" className={`text-[10.5px] ${s.missing ? 'text-warn' : 'text-muted'}`}>
            {gridCodeSourceLine(s)}{tag && s.source !== 'default' && !s.unreadable ? ` · ${tag}` : ''}
          </span>
        )}
        {tracker.data?.basis === 'legacy_tracker' && tracker.data.kept > 0 && (
          <span data-testid="grid-code-legacy" className="text-[10.5px] text-muted">
            {'The TRGC chain kept from before the grid code was a project setting ends when you set one here. '}
            {tracker.data.kept === 1
              ? 'The 1 deliverable recorded stays kept.'
              : `The ${tracker.data.kept} deliverables recorded stay kept.`}
          </span>
        )}
        {/* cleared once SAGC/TRGC is in force again: the records show in the chain then */}
        {keptNotice !== null && !s?.trgc && (
          <span role="status" data-testid="grid-code-kept" className="text-[10.5px] text-muted">
            {keptLine(keptNotice)}
          </span>
        )}
        {save.isError && <span role="alert" className="text-[10.5px] text-danger">{errorText(save.error)}</span>}
      </span>
    </Field>
  )
}
