import { useEffect, useMemo, useRef, useState } from 'react'
import { foundValuesText as words } from '../../texts/parts/foundValues'
import { Button, MainButton } from '../../ui/Button'
import { DataTable } from '../../ui/table/DataTable'
import { StatusWord } from '../../ui/StatusWord'
import { Field } from '../../ui/Field'
import { Band } from '../../ui/Band'
import type { Column } from '../../ui/contracts'
import { Empty } from '../../ui/states/Empty'
import { Loading } from '../../ui/states/Loading'
import { bulkIds, initialIds, isSelectable, needsLook, normalizeFoundList, ownNumberFault, overrideIsCurrent, reconcileIds, sameRange, targetKey, visibleSelection } from './foundChoice'
import type { FoundChoice, FoundList, FoundOverride, FoundRow, OwnDraft } from './foundTypes'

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
  const chars = Array.from(safe(value))
  const cut = chars.length > max
  const marked = chars.slice(0, max).join('').replace(/[\u0000-\u001f\u007f-\u009f\u00ad\u034f\u061c\u115f-\u1160\u17b4-\u17b5\u180b-\u180f\u200b-\u200f\u2028-\u202e\u2060-\u206f\ufe00-\ufe0f\ufeff\ufff0-\uffff]/g, char => `⟦U+${char.codePointAt(0)!.toString(16).toUpperCase().padStart(4, '0')}⟧`)
  return `${marked}${cut ? '…' : ''}`
}
const placeText = (place: Record<string, unknown>) => {
  const parts = [
    typeof place.file === 'string' && place.file ? place.file : null,
    typeof place.text === 'string' && place.text ? place.text : null,
    !(typeof place.text === 'string' && place.text) && typeof place.sheet === 'string' && place.sheet ? words.sheet(place.sheet) : null,
    !(typeof place.text === 'string' && place.text) && (typeof place.cell === 'string' || typeof place.cell === 'number') ? words.cell(place.cell) : null,
    !(typeof place.text === 'string' && place.text) && (typeof place.row === 'string' || typeof place.row === 'number') ? words.row(place.row) : null,
    !(typeof place.text === 'string' && place.text) && (typeof place.page === 'string' || typeof place.page === 'number') ? words.page(place.page) : null,
  ].filter((value): value is string => !!value)
  return parts.join(', ') || words.whereUnknown
}
const rowState = (row: FoundRow) => words.state[row.state] ?? words.state.not_confirmed
const unitText = (unit: string | null | undefined) => unit ? display(unit, 64) : ''
const leftReason = (item: Record<string, unknown>) => words.reasons[String(item.reason)] ?? (typeof item.message === 'string' && item.message ? item.message : words.leftUnknown)
const objectLabel = (value: unknown) => { const item = value && typeof value === 'object' ? value as Record<string, unknown> : {}; return typeof item.label === 'string' ? item.label : typeof item.name === 'string' ? item.name : words.unmatched }
const leftLocation = (item: Record<string, unknown>) => {
  const source = item.source && typeof item.source === 'object' ? item.source as Record<string, unknown> : {}
  const text = [source.filename ?? source.file, source.sheet, source.cell, source.row, source.page].filter(value => typeof value === 'string' || typeof value === 'number').map(value => safe(value))
  return text.join(', ') || words.whereUnknown
}

export function FoundValues({ found, onApply, applying = false, refused, readOnly, loading, unreadable, done, filter = '', onFilter }: FoundValuesProps) {
  const normalized = useMemo(() => normalizeFoundList(found), [found])
  const rows = normalized.values
  const ids = rows.map(row => row.id)
  const fingerprint = rows.map(row => [row.id, row.state, row.label, row.value, row.unit, row.currency, row.money_year, row.now, row.now_known, row.project_unit, row.suggestion, row.allowed, row.target, row.place, row.quote].map(targetKey).join('\u001f')).join('\u001e')
  const [selected, setSelected] = useState<string[]>(() => initialIds(normalizeFoundList(found).values))
  const [dropped, setDropped] = useState(0)
  const [page, setPage] = useState(0)
  const [expanded, setExpanded] = useState<string[]>([])
  const [drafts, setDrafts] = useState<Record<string, OwnDraft>>({})
  const [choices, setChoices] = useState<Record<string, FoundOverride>>({})
  const applyingRef = useRef(false)
  const prevFingerprint = useRef(fingerprint)
  useEffect(() => {
    if (prevFingerprint.current === fingerprint) return
    const byId = new Map(rows.map(row => [row.id, row]))
    const staleChoiceIds = new Set(Object.entries(choices).filter(([id, choice]) => !overrideIsCurrent(byId.get(id), choice)).map(([id]) => id))
    const staleDraftIds = new Set(Object.entries(drafts).filter(([id, draft]) => {
      const row = byId.get(id)
      return !row?.allowed || !sameRange(row.allowed, draft.range) || targetKey(row.suggestion ?? null) !== targetKey(draft.suggestion)
    }).map(([id]) => id))
    const removed = new Set([...staleChoiceIds, ...staleDraftIds])
    const nextIds = new Set(ids)
    const ineligibleIds = new Set(rows.filter(row => !isSelectable(row)).map(row => row.id))
    const droppedCount = selected.filter(id => !nextIds.has(id) || staleChoiceIds.has(id) || ineligibleIds.has(id)).length
    setSelected(current => current.filter(id => nextIds.has(id) && !staleChoiceIds.has(id) && !ineligibleIds.has(id)))
    setDropped(droppedCount)
    setChoices(current => Object.fromEntries(Object.entries(current).filter(([id]) => nextIds.has(id) && !staleChoiceIds.has(id))))
    setDrafts(current => Object.fromEntries(Object.entries(current).filter(([id]) => nextIds.has(id) && !removed.has(id))))
    prevFingerprint.current = fingerprint
  }, [fingerprint, ids, rows, selected, choices, drafts])

  const filtered = useMemo(() => {
    const needle = filter.trim().toLocaleLowerCase()
    const arranged = [...rows].sort((a, b) => Number(needsLook(b)) - Number(needsLook(a)))
    return needle ? arranged.filter(row => [row.label, safe(row.value), safe(row.now), placeText(row.place), safe(row.quote)].join(' ').toLocaleLowerCase().includes(needle)) : arranged
  }, [rows, filter])
  const pageCount = Math.max(1, Math.ceil(filtered.length / 1000))
  useEffect(() => { setPage(current => Math.min(current, pageCount - 1)) }, [pageCount])
  const pageRows = filtered.slice(page * 1000, (page + 1) * 1000)
  const byId = new Map(rows.map(row => [row.id, row]))
  const staleChoiceIds = new Set(Object.entries(choices).filter(([id, choice]) => !overrideIsCurrent(byId.get(id), choice)).map(([id]) => id))
  const currentChoices = Object.fromEntries(Object.entries(choices).filter(([id]) => !staleChoiceIds.has(id)))
  const currentDrafts = Object.fromEntries(Object.entries(drafts).filter(([id, draft]) => {
    const row = byId.get(id)
    return !!row?.allowed && sameRange(row.allowed, draft.range) && targetKey(row.suggestion ?? null) === targetKey(draft.suggestion)
  }))
  const activeSelected = selected.filter(id => {
    const row = byId.get(id)
    return row !== undefined && isSelectable(row) && !staleChoiceIds.has(id)
  })
  const selectedVisible = visibleSelection(activeSelected, rows, pageRows.map(row => row.id))
  const selectedRows = rows.filter(row => activeSelected.includes(row.id) && isSelectable(row) && (row.value !== null || !!currentChoices[row.id]))
  const canApply = !applying && !readOnly && selectedRows.length > 0
  const toggle = (id: string, checked: boolean) => {
    const row = rows.find(item => item.id === id)
    if (checked && row && (!isSelectable(row) || (row.value === null && !currentChoices[row.id]))) return
    const siblingIds = checked && row?.state === 'conflict'
      ? rows.filter(other => other.id !== row.id && targetKey(other.target) === targetKey(row.target)).map(other => other.id)
      : []
    if (siblingIds.length) setChoices(current => Object.fromEntries(Object.entries(current).filter(([key]) => !siblingIds.includes(key))))
    setSelected(current => {
      if (!checked) return current.filter(item => item !== id)
      return [...new Set([...current.filter(item => !siblingIds.includes(item)), id])]
    })
  }
  const chooseSuggestion = (row: FoundRow) => {
    if (!row.suggestion || row.suggestion.value === null) return
    const siblingIds = row.state === 'conflict' ? rows.filter(other => other.id !== row.id && targetKey(other.target) === targetKey(row.target)).map(other => other.id) : []
    setChoices(current => ({ ...Object.fromEntries(Object.entries(current).filter(([id]) => !siblingIds.includes(id))), [row.id]: { kind: 'suggestion', value: row.suggestion!.value, unit: row.suggestion!.unit, reason: row.suggestion!.reason, range: row.allowed ? { ...row.allowed } : null } }))
    setSelected(current => [...new Set([...current.filter(id => !siblingIds.includes(id)), row.id])])
  }
  const chooseYours = (row: FoundRow) => {
    const draft = currentDrafts[row.id]
    if (!row.allowed || !draft || ownNumberFault(draft.text, row.allowed)) return
    const siblingIds = row.state === 'conflict' ? rows.filter(other => other.id !== row.id && targetKey(other.target) === targetKey(row.target)).map(other => other.id) : []
    setChoices(current => ({ ...Object.fromEntries(Object.entries(current).filter(([id]) => !siblingIds.includes(id))), [row.id]: { kind: 'yours', value: draft.text, unit: row.allowed!.unit, range: { ...row.allowed! }, suggestion: row.suggestion ?? null } }))
    setSelected(current => [...new Set([...current.filter(id => !siblingIds.includes(id)), row.id])])
  }
  const apply = async () => {
    if (!canApply || applyingRef.current) return
    applyingRef.current = true
    try {
      const payload: FoundChoice[] = selectedRows.map(row => {
        const choice = currentChoices[row.id]
        if (!choice) return { id: row.id, kind: 'file' }
        if (choice.kind === 'suggestion') return { id: row.id, kind: 'suggestion' }
        return { id: row.id, kind: 'yours', value: choice.value, unit: choice.unit }
      })
      await onApply(payload)
    }
    finally { applyingRef.current = false }
  }
  const columns: Column<FoundRow>[] = [
    { id: 'use', label: words.use, value: row => activeSelected.includes(row.id), show: row => (
      <input aria-label={`${words.use} ${display(row.label, 200)}; ${rowState(row)}${row.value === null && !currentChoices[row.id] ? `; ${words.noValue}` : ''}`} type="checkbox" checked={activeSelected.includes(row.id) && (row.value !== null || !!currentChoices[row.id])} disabled={!isSelectable(row) || (row.value === null && !currentChoices[row.id]) || !!readOnly || applying}
        onChange={event => toggle(row.id, event.currentTarget.checked)} />
    ) },
    { id: 'value', label: words.value, value: row => display(currentChoices[row.id] ? currentChoices[row.id].value : row.value, expanded.includes(`${row.id}:value`) ? 5000 : 300), show: row => {
      const chosen = currentChoices[row.id]
      const value = chosen ? chosen.value : row.value
      const unit = chosen ? chosen.unit : row.unit
      const shownValue = display(value, expanded.includes(`${row.id}:value`) ? 5000 : 300)
      const suggestionExpanded = expanded.includes(`${row.id}:suggestion`)
      const suggestionText = row.suggestion ? words.suggestion(display(row.suggestion.value, suggestionExpanded ? 5000 : 300), unitText(row.suggestion.unit), display(row.suggestion.reason, suggestionExpanded ? 600 : 300)) : ''
      return <div className="grid gap-ui-tag-y">
        <span className="font-semibold">{display(row.label, 200)}</span>
        <span className="whitespace-pre-wrap wrap-anywhere">
          {shownValue}{unit && ` ${unitText(unit)}`}{row.currency && !chosen && ` ${display(row.currency, 32)}`}{row.money_year && !chosen && ` (${row.money_year})`}
          {chosen && <StatusWord kind="neutral" word={chosen.kind === 'yours' ? words.yours : words.suggested} />}
          {safe(value).length > 300 && <Button label={expanded.includes(`${row.id}:value`) ? words.showLess : words.showAll} onClick={() => setExpanded(old => old.includes(`${row.id}:value`) ? old.filter(id => id !== `${row.id}:value`) : [...old, `${row.id}:value`])} />}
        </span>
        {chosen && <Button label={words.useFileValue} onClick={() => { setChoices(current => Object.fromEntries(Object.entries(current).filter(([id]) => id !== row.id))); if (row.value === null) setSelected(current => current.filter(id => id !== row.id)) }} disabled={readOnly || applying ? words.unavailable : undefined} />}
        {row.suggestion && <div className="grid gap-ui-tag-y">
          <p className="whitespace-pre-wrap wrap-anywhere">{display(suggestionText, suggestionExpanded ? 6000 : 700)}</p>
          {(safe(row.suggestion.value).length > 300 || row.suggestion.reason.length > 300) && <Button label={suggestionExpanded ? words.showLess : words.showAll} onClick={() => setExpanded(old => suggestionExpanded ? old.filter(id => id !== `${row.id}:suggestion`) : [...old, `${row.id}:suggestion`])} />}
          <Button label={words.useSuggestion} onClick={() => chooseSuggestion(row)} disabled={readOnly || applying ? words.unavailable : row.suggestion.value === null ? words.suggestionMissing : undefined} />
        </div>}
        {row.allowed ? <div className="grid gap-ui-tag-y">
          <Field id={`found-own-${row.id}`} label={words.ownLabel(display(row.label, 200))} value={currentDrafts[row.id]?.text ?? ''} unit={unitText(row.allowed.unit) || undefined} input={{ type: 'number' }} fault={currentDrafts[row.id]?.text ? words.ownFault(ownNumberFault(currentDrafts[row.id].text, row.allowed)) : undefined} readOnly={readOnly} onChange={text => setDrafts(current => ({ ...current, [row.id]: { text, range: { ...row.allowed! }, suggestion: row.suggestion ?? null } }))} />
          <Button label={words.useYours(display(row.label, 200))} onClick={() => chooseYours(row)} disabled={readOnly || applying ? words.unavailable : ownNumberFault(currentDrafts[row.id]?.text ?? '', row.allowed) ? words.ownFault(ownNumberFault(currentDrafts[row.id]?.text ?? '', row.allowed)) : undefined} />
        </div> : row.state === 'not_confirmed' && <p>{words.ownUnavailable}</p>}
        {row.value === null && !row.suggestion && !row.allowed && <p>{words.noValue}</p>}
      </div>
    } },
    { id: 'file', label: words.file, value: row => [display(row.quote ?? row.value, expanded.includes(`${row.id}:quote`) ? 600 : 300), unitText(row.unit), row.currency ? display(row.currency, 32) : '', row.money_year ? String(row.money_year) : ''].filter(Boolean).join(' '), show: row => <span className="whitespace-pre-wrap wrap-anywhere">{display(row.quote ?? row.value, expanded.includes(`${row.id}:quote`) ? 600 : 300)}{unitText(row.unit) && ` ${unitText(row.unit)}`}{row.currency && ` ${display(row.currency, 32)}`}{row.money_year && ` (${row.money_year})`}{(row.quote?.length ?? 0) > 300 && <Button label={expanded.includes(`${row.id}:quote`) ? words.showLess : words.showAll} onClick={() => setExpanded(old => old.includes(`${row.id}:quote`) ? old.filter(id => id !== `${row.id}:quote`) : [...old, `${row.id}:quote`])} />}</span> },
    { id: 'where', label: words.where, value: row => display(placeText(row.place)), show: row => <span className="whitespace-pre-wrap wrap-anywhere">{display(placeText(row.place))}</span> },
    { id: 'project', label: words.project, value: row => row.now_known ? display(row.now) : '', show: row => <span>{row.now_known ? `${display(row.now)}${row.project_unit ? ` ${unitText(row.project_unit)}` : ''}` : '—'} {row.state === 'replaces_typed' && <StatusWord kind="neutral" word={words.yours} />}</span> },
    { id: 'state', label: words.stateHeading, value: row => rowState(row), show: row => <StatusWord kind={row.state === 'new' ? 'new' : needsLook(row) ? 'attention' : 'neutral'} word={rowState(row)} /> },
  ]

  if (loading) return <Loading state="loading" what={words.title} />
  if (unreadable) return <p className="text-ui text-text" role="alert">{unreadable}</p>
  if (!rows.length && !normalized.left_out.length && normalized.overflow === 0) return <Empty text={words.noRows} />
  return <section className="grid gap-ui-field-x text-ui text-text" aria-label={words.title}>
    <p>{words.contract}</p>
    {readOnly && <Band kind="viewOnly" text={readOnly} />}
    {onFilter && <label className="grid max-w-ui-input gap-1">{words.filter}<input className="ui-focus min-h-ui-control rounded-ui border border-control bg-bg px-ui-field-x" value={filter} onChange={event => { onFilter(event.currentTarget.value); setPage(0) }} /></label>}
    <div className="flex flex-wrap items-center gap-ui-field-x">
      <Button label={words.all} onClick={() => setSelected(current => [...new Set([...current.filter(id => !staleChoiceIds.has(id)), ...bulkIds(filtered.filter(row => !staleChoiceIds.has(row.id)))])])} disabled={readOnly || applying ? words.unavailable : undefined} />
      <Button label={words.none} onClick={() => setSelected([])} disabled={readOnly || applying ? words.unavailable : undefined} />
      <span onClickCapture={event => {
        if (event.detail > 1) {
          event.preventDefault()
          event.stopPropagation()
        }
      }}>
        <MainButton label={words.apply(selectedRows.length)} onClick={apply} disabled={!canApply ? (readOnly || applying ? words.unavailable : words.needSelection) : undefined} />
      </span>
      {pageCount > 1 && <><Button label={words.previous} onClick={() => setPage(Math.max(0, page - 1))} disabled={page === 0 ? words.firstPage : undefined} /><span>{words.rows(page * 1000 + 1, Math.min((page + 1) * 1000, filtered.length), filtered.length)}</span><Button label={words.next} onClick={() => setPage(Math.min(pageCount - 1, page + 1))} disabled={page + 1 >= pageCount ? words.lastPage : undefined} /></>}
    </div>
    {selectedVisible.hidden > 0 && <p role="status">{words.hidden(selectedVisible.hidden)}</p>}
    {dropped > 0 && <p role="status">{words.dropped(dropped)}</p>}
    {refused && <p role="alert">{refused}</p>}
    {applying && <p role="status">{words.applying}</p>}
    {done !== undefined && <p role="status">{words.done(done)}</p>}
    {!!normalized.overflow && <p role="status">{words.overflow(normalized.overflow, normalized.inputCount ?? rows.length)}</p>}
    <DataTable label={words.title} columns={columns} rows={pageRows} rowId={row => row.id} cap={1000} empty={{ text: words.noRows }} />
    {!!normalized.left_out.length && <details><summary className="ui-focus cursor-pointer font-semibold">{words.leftOut(normalized.left_out.length)}</summary><ul className="grid gap-ui-tag-y">{normalized.left_out.map((item, i) => <li key={i}><span>{display(item.label ?? objectLabel(item.item), 200)}</span><span> — {display(leftReason(item), 300)}</span><span className="block text-ink-600">{display(leftLocation(item), 300)}</span></li>)}</ul></details>}
  </section>
}
