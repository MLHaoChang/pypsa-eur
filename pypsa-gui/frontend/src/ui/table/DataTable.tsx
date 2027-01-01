// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { Fragment, useId, useMemo, useRef, useState } from 'react'
import { defaultRangeExtractor, measureElement, observeElementRect, useVirtualizer } from '@tanstack/react-virtual'
import { tableText as words } from '../../texts/parts/table'
import { Button, TextLink } from '../Button'
import { Options } from '../Choice'
import { Dialog } from '../Dialog'
import { StatusWord } from '../StatusWord'
import type { Cell, DataTableProps, SortBy } from '../contracts'
import { yesNoOptions } from './tableClipboard'
import { useTableEditing } from './useTableEditing'

const ROW_CAP = 1000
const VIEW_ROWS = 12

function isMissing(value: Cell): boolean {
  return value === null || (typeof value === 'number' && Number.isNaN(value))
}

function compare(left: Cell, right: Cell, down: boolean) {
  const missingLeft = isMissing(left)
  const missingRight = isMissing(right)
  if (missingLeft || missingRight) return Number(missingLeft) - Number(missingRight)
  const leftNumber = typeof left === 'number'
  const rightNumber = typeof right === 'number'
  const order = leftNumber && rightNumber
    ? Number(left > right) - Number(left < right)
    : leftNumber !== rightNumber
      ? Number(rightNumber) - Number(leftNumber)
      : String(left).localeCompare(String(right))
  return down ? -order : order
}

const CELL = 'h-ui-row whitespace-nowrap border-b border-line px-ui-field-x align-middle'
const STICKY = 'sticky start-0 z-10'
const TICK = `${STICKY} h-ui-row min-w-ui-control border-b border-line text-center`
const EDITOR = 'ui-focus h-ui-control w-full min-w-ui-unit rounded-ui border bg-bg px-ui-field-x text-ui-table'

/** A sortable table. Rows stay owned by its caller. */
export function DataTable<Row>(props: DataTableProps<Row>) {
  const { label, columns, rows, rowId, rowKind, sort, select, readOnly, onOpenRow,
    cap, total, loading, empty, error, onRetry, outOfDate, onEdit } = props
  const [localSort, setLocalSort] = useState<SortBy>(null)
  const by = sort ? sort.by : localSort
  const orderBy = columns.find(column => column.id === by?.columnId)
  const totalRows = useMemo(() => rows.filter(row => rowKind?.(row) === 'total'), [rows, rowKind])
  const regularRows = useMemo(() => rows.filter(row => rowKind?.(row) !== 'total'), [rows, rowKind])
  const ordered = useMemo(() =>
    !sort && orderBy && by ? [...regularRows].sort((left, right) =>
      compare(orderBy.value(left), orderBy.value(right), by.down),
    ) : regularRows, [by, orderBy, regularRows, sort])
  const capRows = cap !== undefined && Number.isFinite(cap)
    ? Math.min(Math.max(Math.trunc(cap), 0), ROW_CAP) : ROW_CAP
  const shown = useMemo(() => [...ordered.slice(0, capRows), ...totalRows], [capRows, ordered, totalRows])
  const rowCount = total ?? regularRows.length
  const shownCount = shown.length - totalRows.length
  const columnCount = columns.length + Number(!!select) + Number(!!onOpenRow)
  const id = useId()
  const captionId = `${id}-label`
  const staleId = `${id}-stale`
  const readOnlyId = `${id}-read-only`
  const describedBy = [outOfDate && staleId, readOnly && readOnlyId].filter(Boolean).join(' ') || undefined
  const edit = useTableEditing(props, ordered, shown, shownCount)
  const grid = !!onEdit
  const rowSize = useRef(1)
  const estimateSize = () => rowSize.current
  const virtual = shown.length > VIEW_ROWS
  const viewport = useVirtualizer({
    count: shown.length,
    enabled: virtual,
    getScrollElement: () => edit.scroller.current,
    getItemKey: index => rowId(shown[index]),
    estimateSize,
    rangeExtractor: range => {
      const items = defaultRangeExtractor(range)
      if (!grid) return items
      // A focused or edited row must survive scrolling off screen, and an
      // arrow key must be able to focus the next row before scroll catches up.
      const pinned = [edit.activeRow, edit.draftRow].filter(index => index >= 0)
      return [...new Set([...items, ...pinned])].sort((left, right) => left - right)
    },
    // An unmeasured container still draws a small initial window. Hidden
    // containers get a real window on the first nonzero ResizeObserver report.
    initialRect: { width: 0, height: estimateSize() },
    observeElementRect: (instance, notify) => observeElementRect(instance, rect => {
      if (rect.height && instance.scrollElement) {
        const measured = Number.parseFloat(getComputedStyle(instance.scrollElement).getPropertyValue('--ui-row'))
        if (measured > 0 && measured !== rowSize.current) {
          rowSize.current = measured
          instance.measure()
        }
        notify(rect)
      }
    }),
    measureElement: (element, entry, instance) => measureElement(element, entry, instance) || estimateSize(),
  })

  const changeSort = (columnId: string) => {
    const next = { columnId, down: by?.columnId === columnId && !by.down }
    if (sort) sort.onSort(next)
    else setLocalSort(next)
  }
  const selected = new Set(select?.ids)
  for (const row of totalRows) selected.delete(rowId(row))
  const shownIds = shown.slice(0, shownCount).map(rowId)
  const allShownSelected = shownIds.length > 0 && shownIds.every(key => selected.has(key))
  const toggleRow = (key: string) => {
    if (!select) return
    if (selected.has(key)) selected.delete(key)
    else {
      if (!select.several) selected.clear()
      selected.add(key)
    }
    select.onSelect([...selected])
  }
  const toggleShown = () => {
    for (const key of shownIds) {
      if (allShownSelected) selected.delete(key)
      else selected.add(key)
    }
    select?.onSelect([...selected])
  }

  const renderRow = (row: Row, index: number) => {
    const key = rowId(row)
    const kind = rowKind?.(row)
    const rowLabel = String(columns[0]?.value(row) ?? key)
    const rowIndex = kind === 'total' ? rowCount + index - shownCount : index
    const cellRole = grid ? 'gridcell' : undefined
    const tint = kind === 'different' ? 'bg-attention-tint' : selected.has(key) ? 'bg-chosen-tint' : ''
    return (
      <tr aria-rowindex={rowIndex + 2} className={kind === 'total' ? 'font-semibold' : undefined}
        data-index={index} key={key} ref={virtual ? viewport.measureElement : undefined}>
        {select && <td className={`${TICK} ${tint || 'bg-bg'}`} role={cellRole}>
          {kind !== 'total' && <input aria-label={words.select(rowLabel)} className="ui-focus"
            checked={selected.has(key)} name={select.several ? undefined : id}
            onChange={() => toggleRow(key)} type={select.several ? 'checkbox' : 'radio'} />}
        </td>}
        {columns.map((column, columnIndex) => {
          const value = column.value(row)
          const reason = isMissing(value) ? (column.missingReason?.(row) ?? words.notCalculated) : undefined
          const content = isMissing(value)
            ? <span title={reason}><span aria-hidden="true">{words.missing}</span><span className="sr-only">{reason}</span></span>
            : column.show ? column.show(row) : String(value)
          const position = { rowId: key, columnId: column.id }
          const active = edit.active?.rowId === key && edit.active.columnId === column.id
          const draft = edit.draft?.rowId === key && edit.draft.columnId === column.id ? edit.draft : null
          const selectedCell = grid && edit.ranged && kind !== 'total'
            && index >= edit.rowStart && index <= edit.rowEnd && columnIndex >= edit.columnStart && columnIndex <= edit.columnEnd
          const background = selectedCell ? 'bg-chosen-tint' : tint || (column.current ? 'bg-chosen-tint' : 'bg-bg')
          const staleFault = column.edit?.fault?.(row)
          const locked = edit.locked(row, column)
          const fault = draft?.fault ?? staleFault
          const help = fault ? undefined : draft?.help
          const helpId = `${id}-help-${index}-${columnIndex}`
          const faultId = `${id}-fault-${index}-${columnIndex}`
          const editor = draft && column.edit ? (() => {
            const input = column.edit.input
            const options = input.type === 'select' ? input.options : input.type === 'yesNo' ? yesNoOptions : null
            const common = {
              'aria-label': column.label,
              'aria-describedby': fault ? faultId : help ? helpId : undefined,
              'aria-invalid': fault ? true : undefined,
              'data-table-editor': '',
              autoFocus: true,
              className: `${EDITOR} ${fault ? 'border-failed' : 'border-control'}`,
              onBlur: () => edit.commit(row, column, index, columnIndex),
              onKeyDown: (event: React.KeyboardEvent) => {
                if (event.nativeEvent.isComposing) return
                if (event.key === 'Enter' || event.key === 'Tab' || event.key === 'Escape') {
                  event.preventDefault()
                  event.stopPropagation()
                  if (event.key === 'Escape') edit.cancel()
                  else edit.commit(row, column, index, columnIndex, event.key, event.shiftKey)
                }
              },
              value: draft.text,
            }
            return options ? <select {...common} onChange={event => edit.setDraft({ ...draft, text: event.target.value, fault: undefined })}>
              <Options options={options} value={draft.text} />
            </select> : <input {...common} inputMode={input.type === 'number' ? 'decimal' : undefined}
              type={input.type === 'date' ? 'date' : 'text'}
              onChange={event => edit.setDraft({ ...draft, text: event.target.value, fault: undefined })} />
          })() : null
          return (
            <td aria-readonly={grid && locked ? true : undefined} aria-selected={selectedCell || undefined}
              className={`${CELL} ${background} ${grid ? 'ui-focus focus-visible:-outline-offset-2' : ''} ${columnIndex === 0 ? (select ? 'sticky start-ui-control z-10' : STICKY) : ''} ${column.align === 'end' ? 'text-end tabular-nums' : ''}`}
              data-current={column.current ? '' : undefined} data-table-cell={grid ? '' : undefined} key={column.id} role={cellRole}
              tabIndex={grid ? (active && !draft ? 0 : -1) : undefined}
              onFocus={grid ? event => { if (event.target === event.currentTarget) edit.focusCell(position) } : undefined}
              onKeyDown={grid ? event => edit.navigate(event, row, column, index, columnIndex) : undefined}
              onDoubleClick={grid && kind !== 'total' ? event => {
                if (!(event.target as Element).closest('input, select, a, button')) edit.enter(row, column)
              } : undefined}
              onMouseDown={grid ? event => {
                if (event.button !== 0 || (event.target as Element).closest('input, select, a, button')) return
                event.preventDefault()
                edit.move(position, event.shiftKey)
              } : undefined}
              onMouseEnter={grid ? event => { if (event.buttons === 1 && !draft) edit.move(position, true) } : undefined}>
              {editor ?? content}
              {columnIndex === 0 && kind === 'different' && <span className="ms-2 text-ui-small text-attention">{words.different}</span>}
              {fault && <div className="text-ui-small text-failed" id={faultId} role="alert">{fault}</div>}
              {help && <div className="text-ui-small text-ink-600" id={helpId}>{help}</div>}
            </td>
          )
        })}
        {onOpenRow && <td className={`${CELL} ${tint}`} role={cellRole}>
          <TextLink label={words.open(rowLabel)} onClick={() => onOpenRow(key)} />
        </td>}
      </tr>
    )
  }
  const space = (height: number) => height > 0 &&
    <tr aria-hidden="true"><td className="p-0" colSpan={columnCount} style={{ height }} /></tr>
  let edge = 0

  return (
    <section aria-busy={loading || undefined} aria-label={label} className="text-ui-table text-text">
      {outOfDate && <p aria-label={`${words.outOfDate}. ${outOfDate}`} className="mb-2" id={staleId} role="status">
        <StatusWord kind="outOfDate" word={words.outOfDate} /> {outOfDate}
      </p>}
      {readOnly && <p className="mb-2 bg-plain-tint px-ui-field-x py-2 text-ink-700" id={readOnlyId}>{readOnly}</p>}
      {error && <div className="mb-2 flex flex-wrap items-center gap-2 text-failed">
        <p role="alert">{error}</p>
        {onRetry && <Button label={words.retry} onClick={onRetry} />}
      </div>}
      {loading && <p role="status">{words.loading}</p>}
      {edit.notice && <p className="mb-2 text-failed" role="alert">{edit.notice}</p>}
      {shown.length === 0 && rowCount === 0 && !loading && !error && <div className="flex flex-wrap items-center gap-2">
        <p>{empty.text}</p>
        {empty.action && <Button {...empty.action} />}
        {empty.second && <Button {...empty.second} />}
      </div>}
      {shownCount < rowCount &&
        <p className="mb-2 text-ui-small text-ink-700">{words.rowCount(shownCount, rowCount)}</p>}
      {shown.length > 0 && <div className="max-h-[calc(var(--ui-row)*12)] overflow-auto" ref={edit.scroller}>
        <table aria-describedby={describedBy} aria-labelledby={captionId}
          aria-readonly={grid && readOnly ? true : undefined} aria-rowcount={rowCount + totalRows.length + 1}
          className="w-full border-separate border-spacing-0" role={grid ? 'grid' : undefined}>
          <caption className="sr-only" id={captionId}>{label}</caption>
          <thead className="sticky top-0 z-20 bg-bg">
            <tr aria-rowindex={1}>
              {select && <th aria-label={words.selection} className={`${TICK} bg-bg`} scope="col">
                {select.several && <input aria-label={words.selectVisible} className="ui-focus"
                  checked={allShownSelected} onChange={toggleShown} type="checkbox" />}
              </th>}
              {columns.map((column, index) => (
                <th aria-sort={column.id === by?.columnId ? (by.down ? 'descending' : 'ascending') : undefined}
                  className={`${CELL} ${index === 0 ? (select ? 'sticky start-ui-control z-10' : STICKY) : ''} ${column.current ? 'bg-chosen-tint' : 'bg-bg'} ${column.align === 'end' ? 'text-end' : 'text-start'} font-semibold`}
                  data-current={column.current ? '' : undefined} key={column.id} scope="col">
                  {column.onOpen ? <TextLink label={column.label} onClick={column.onOpen} /> : <span>{column.label}</span>}
                  {column.unit && <> ({column.unit})</>}
                  {column.sortable && <button aria-label={words.sortBy(column.label)}
                    className="ui-focus ms-2 min-h-ui-control cursor-pointer px-ui-field-x" onClick={() => changeSort(column.id)} type="button">
                    {column.id === by?.columnId ? (by.down ? '↓' : '↑') : '↕'}
                  </button>}
                </th>
              ))}
              {onOpenRow && <th className={CELL} scope="col">{words.actions}</th>}
            </tr>
          </thead>
          <tbody>
            {virtual ? viewport.getVirtualItems().map(item => {
              const gap = item.start - edge
              edge = item.end
              return <Fragment key={item.key}>{space(gap)}{renderRow(shown[item.index], item.index)}</Fragment>
            }) : shown.map(renderRow)}
            {virtual && space(viewport.getTotalSize() - edge)}
          </tbody>
        </table>
      </div>}
      {shown.length > 0 && columns.length > 0 && <div className="mt-1 flex flex-wrap items-center gap-3 text-ui-small">
        <button className="ui-focus min-h-ui-control cursor-pointer underline"
          onClick={() => void edit.copyTable()} type="button">{edit.hasSelection ? words.copySelection : words.copyTable}</button>
        <label className="inline-flex min-h-ui-control items-center gap-2">
          <input checked={edit.headers} className="ui-focus" onChange={event => edit.setHeaders(event.target.checked)} type="checkbox" />
          {words.includeHeaders}
        </label>
        {edit.copied && <span role="status">{words.copied}</span>}
      </div>}
      {edit.pending && <Dialog title={words.confirmPaste(edit.pending.count)} open onClose={edit.dismiss}
        actions={[{ label: words.cancel, onClick: edit.dismiss }, { label: words.paste, onClick: edit.confirm }]}>
        <p>{words.confirmPasteBody}</p>
      </Dialog>}
    </section>
  )
}
