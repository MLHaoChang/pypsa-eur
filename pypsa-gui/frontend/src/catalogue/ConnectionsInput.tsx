/**
 * The connections a battery's automatic control watches (BATTERY-RELIEF-2): one tick per grid connection
 * as the server selects them (the flow's connection row), or per link where it finds none; a save refuses any other. The form holds the stored text, a JSON list of names. A stored name that is no longer a connection stays
 * ticked and flagged until it is taken out.
 */
import type { ReactNode } from 'react'
import { useQuery } from '@tanstack/react-query'
import { networkApi } from '../api/network'
import type { Link } from '../api/types'
import { useProjectFlow } from '../hooks/useProjectFlow'
import { FieldLabel, type FS, type SetFS } from '../layout/properties/cardKit'
import { useUIStore } from '../store/uiStore'
import { nk } from '../utils/queryKeys'

export function storedNames(text: string | undefined): string[] {
  try {
    const value: unknown = JSON.parse(text || '[]')
    return Array.isArray(value) ? value.filter((x): x is string => typeof x === 'string') : []
  } catch {
    return []
  }
}

export function ConnectionsInput({ label, k, fs, set, badge }: {
  label: string; k: string; fs: FS; set: SetFS; badge?: ReactNode
}) {
  const project = useUIStore(s => s.currentProject)
  const { section, isPending: flowPending } = useProjectFlow()
  const links = useQuery({ queryKey: nk(project, 'links'), queryFn: networkApi.getLinks, staleTime: 30_000 })
  const imports = section('connection')?.connection_limit?.links
  const all = links.data as Link[] | undefined
  // No connection row, or an unreadable flow: every link is offered, and the save refuses one that is none.
  const known = flowPending ? undefined : imports?.length ? imports : all?.map(l => l.name)
  const ticked = storedNames(fs[k])
  const offered = known ?? []
  const gone = known ? ticked.filter(x => !offered.includes(x)) : []
  const toggle = (name: string, on: boolean) => set(p => {
    const now = storedNames(p[k]).filter(x => x !== name)
    const next = on ? [...now, name].sort() : now
    return { ...p, [k]: next.length ? JSON.stringify(next) : '' }
  })
  const row = (name: string, flag?: string) => (
    <label key={name} className="flex items-center gap-1.5 text-[10px] text-text">
      <input type="checkbox" checked={ticked.includes(name)} onChange={e => toggle(name, e.target.checked)} />
      <span className="break-all">{name}</span>
      {flag && <span className="text-[9px] text-warn">{flag}</span>}
    </label>
  )
  return (
    <fieldset className="col-span-2 flex flex-col gap-0.5" data-testid={`asset-connections-${k}`}>
      <legend className="contents"><FieldLabel className="text-[9px] text-muted" badge={badge}>{label}</FieldLabel></legend>
      {offered.map(name => row(name))}
      {(known ? gone : ticked).map(name => row(name, known ? 'no grid connection of this site: untick it' : undefined))}
      {known && !offered.length && (
        <span className="text-[9px] text-muted">This network has no links. Draw the grid connection as a link first.</span>
      )}
      {links.isError && !known && (
        <span role="alert" className="text-[9px] text-danger">
          The connections could not be read.{' '}
          <button type="button" className="underline" onClick={() => void links.refetch()}>Try again</button>
        </span>
      )}
    </fieldset>
  )
}
