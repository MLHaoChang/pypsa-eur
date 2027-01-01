import { useEffect, useMemo, useRef, useState } from 'react'
import { foundValuesText as words } from '../../texts/parts/foundValues'
import { Button, MainButton } from '../../ui/Button'
import { DataTable } from '../../ui/table/DataTable'
import { StatusWord } from '../../ui/StatusWord'
import { Band } from '../../ui/Band'
import type { Column } from '../../ui/contracts'
import { Empty } from '../../ui/states/Empty'
import { Loading } from '../../ui/states/Loading'
import { initialIds, isSelectable, needsLook, reconcileIds, visibleSelection } from './foundChoice'
import type { FoundChoice, FoundList, FoundRow } from './foundTypes'

export interface FoundValuesProps {
  found: FoundList
  onApply: (choices: FoundChoice[]) => void | Promise<void>
  applying?: boolean
  refused?: string
  readOnly?: string
  loading?: boolean
  unreadable?: string
  done?: number
  filter?: string
  onFilter?: (text: string) => void
}

const safe = (value: unknown): string => {
  if (value == null) return '—'
  if (typeof value === 'string') return value
  if (typeof value === 'number' || typeof value === 'boolean') return String(value)
  try { return JSON.stringify(value) } catch { return '[unavailable]' }
}
const display = (value: unknown, max = 300) => {
  const text = safe(value)
  const marked = text.replace(/[\u200b-\u200f\u202a-\u202e\u2060-\u206f\ufeff]/g, char => `⟦U+${char.codePointAt(0)!.toString(16).toUpperCase()}⟧`)
  return marked.length > max ? `${marked.slice(0, max)}…` : marked
}
const placeText = (place: Record<string, unknown>) => Object.entries(place).map(([key, value]) => `${key}: ${safe(value)}`).join(', ')
const rowState = (row: FoundRow) => words.state[row.state]

export function FoundValues({ found, onApply, applying = false, refused, readOnly, loading, unreadable, done, filter = '', onFilter }: FoundValuesProps) {
  const ids = found.values.map(row => row.id)
  const fingerprint = ids.join('\u0000')
  const [selected, setSelected] = useState<string[]>(() => initialIds(found.values))
  const [dropped, setDropped] = useState(0)
  const [page, setPage] = useState(0)
  const [expanded, setExpanded] = useState<string[]>([])
  const [choices, setChoices] = useState<Record<string, unknown>>({})
  const applyingRef = useRef(false)
  const prevFingerprint = useRef(fingerprint)
  useEffect(() => {
    if (prevFingerprint.current !== fingerprint) {
      const result = reconcileIds(selected, ids)
      setSelected(result.ids)
      setDropped(result.dropped)
      prevFingerprint.current = fingerprint
    }
  }, [fingerprint, ids, selected])

  const filtered = useMemo(() => {
    const needle = filter.trim().toLocaleLowerCase()
    const arranged = [...found.values].sort((a, b) => Number(needsLook(b)) - Number(needsLook(a)))
    return needle ? arranged.filter(row => [row.label, safe(row.value), safe(row.now), placeText(row.place), safe(row.quote)].join(' ').toLocaleLowerCase().includes(needle)) : arranged
  }, [found.values, filter])
  const pageCount = Math.max(1, Math.ceil(filtered.length / 1000))
  const pageRows = filtered.slice(page * 1000, (page + 1) * 1000)
  const selectedVisible = visibleSelection(selected, found.values, pageRows.map(row => row.id))
  const selectedRows = found.values.filter(row => selected.includes(row.id) && isSelectable(row))
  const canApply = !applying && !readOnly && selectedRows.length > 0
  const toggle = (id: string, checked: boolean) => setSelected(current => {
    if (!checked) return current.filter(item => item !== id)
    const row = found.values.find(item => item.id === id)
    const targetKey = row ? JSON.stringify(row.target) : ''
    const withoutConflictSiblings = row?.state === 'conflict'
      ? current.filter(item => JSON.stringify(found.values.find(other => other.id === item)?.target) !== targetKey)
      : current
    return [...new Set([...withoutConflictSiblings, id])]
  })
  const apply = async () => {
    if (!canApply || applyingRef.current) return
    applyingRef.current = true
    try { await onApply(selectedRows.map(row => ({ id: row.id, value: choices[row.id] ?? row.value }))) }
    finally { applyingRef.current = false }
  }
  const columns: Column<FoundRow>[] = [
    { id: 'use', label: words.use, value: row => selected.includes(row.id), show: row => (
      <input aria-label={`${words.use} ${row.label}; ${rowState(row)}`} type="checkbox" checked={selected.includes(row.id)} disabled={!isSelectable(row) || !!readOnly || applying}
        onChange={event => toggle(row.id, event.currentTarget.checked)} />
    ) },
    { id: 'value', label: words.value, value: row => safe(choices[row.id] ?? row.value), show: row => <span className="whitespace-pre-wrap wrap-anywhere">{display(choices[row.id] ?? row.value)}{row.unit && ` ${row.unit}`}{row.currency && ` ${row.currency}`}{row.money_year && ` (${row.money_year})`}</span> },
    { id: 'file', label: words.file, value: row => safe(row.quote), show: row => <span className="whitespace-pre-wrap wrap-anywhere">{display(row.quote ?? row.value, expanded.includes(row.id) ? 5000 : 300)}{row.unit && ` ${row.unit}`}{(row.quote?.length ?? 0) > 300 && <Button label={expanded.includes(row.id) ? 'Show less' : words.showAll} onClick={() => setExpanded(old => old.includes(row.id) ? old.filter(id => id !== row.id) : [...old, row.id])} />}</span> },
    { id: 'where', label: words.where, value: row => placeText(row.place), show: row => <span className="whitespace-pre-wrap wrap-anywhere">{display(placeText(row.place))}</span> },
    { id: 'project', label: words.project, value: row => row.now_known ? safe(row.now) : '', show: row => <span>{row.now_known ? `${display(row.now)}${row.unit ? ` ${row.unit}` : ''}` : '—'} {row.state === 'replaces_typed' && <StatusWord kind="neutral" word={words.yours} />}</span> },
    { id: 'state', label: 'State', value: row => rowState(row), show: row => <StatusWord kind={row.state === 'new' ? 'new' : needsLook(row) ? 'attention' : 'neutral'} word={rowState(row)} /> },
  ]

  if (loading) return <Loading state="loading" what={words.title} />
  if (unreadable) return <p className="text-ui text-text" role="alert">{unreadable}</p>
  if (!found.values.length) return <Empty text={words.noRows} />
  return <section className="grid gap-ui-field-x text-ui text-text" aria-label={words.title}>
    <p>{words.contract}</p>
    {readOnly && <Band kind="viewOnly" text={readOnly} />}
    {onFilter && <label className="grid max-w-ui-input gap-1">{words.filter}<input className="ui-focus min-h-ui-control rounded-ui border border-control bg-bg px-ui-field-x" value={filter} onChange={event => { onFilter(event.currentTarget.value); setPage(0) }} /></label>}
    <div className="flex flex-wrap items-center gap-ui-field-x">
      <Button label={words.all} onClick={() => setSelected(current => [...new Set([...current, ...filtered.filter(row => isSelectable(row) && row.state !== 'conflict').map(row => row.id)])])} disabled={readOnly || applying ? 'This list cannot be changed now.' : undefined} />
      <Button label={words.none} onClick={() => setSelected([])} disabled={readOnly || applying ? 'This list cannot be changed now.' : undefined} />
      <MainButton label={words.apply(selectedRows.length)} onClick={apply} disabled={!canApply ? (readOnly || applying ? 'This list cannot be changed now.' : 'Select a value to use.') : undefined} />
      {pageCount > 1 && <><Button label="Previous rows" onClick={() => setPage(Math.max(0, page - 1))} disabled={page === 0 ? 'First rows are shown.' : undefined} /><span>Rows {page * 1000 + 1}–{Math.min((page + 1) * 1000, filtered.length)} of {filtered.length}</span><Button label="Next rows" onClick={() => setPage(Math.min(pageCount - 1, page + 1))} disabled={page + 1 >= pageCount ? 'Last rows are shown.' : undefined} /></>}
    </div>
    {selectedVisible.hidden > 0 && <p role="status">{words.hidden(selectedVisible.hidden)}</p>}
    {dropped > 0 && <p role="status">{words.dropped(dropped)}</p>}
    {refused && <p role="alert">{refused}</p>}
    {applying && <p role="status">{words.applying}</p>}
    {done !== undefined && <p role="status">{words.done(done)}</p>}
    <DataTable label={words.title} columns={columns} rows={pageRows} rowId={row => row.id} cap={1000} empty={{ text: words.noRows }} />
    {!!found.left_out.length && <details><summary className="ui-focus cursor-pointer font-semibold">{words.leftOut(found.left_out.length)}</summary><ul className="grid gap-ui-tag-y">{found.left_out.map((item, i) => <li key={i}>{display(item.label ?? item.value ?? 'Unmatched item')}: {display(item.reason ?? item.notes ?? 'No matching project field')}</li>)}</ul></details>}
  </section>
}
