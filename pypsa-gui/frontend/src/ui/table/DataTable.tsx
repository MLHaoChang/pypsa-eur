// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { Fragment, useId, useMemo, useRef, useState } from 'react'
import { measureElement, observeElementRect, useVirtualizer } from '@tanstack/react-virtual'
import { tableText as words } from '../../texts/parts/table'
import { Button, TextLink } from '../Button'
import { StatusWord } from '../StatusWord'
import type { Cell, DataTableProps, SortBy } from '../contracts'

const ROW_CAP = 1000
const VIEW_ROWS = 12

function isMissing(value: Cell): value is null {
  return value === null || (typeof value === 'number' && Number.isNaN(value))
}

function compare(left: Cell, right: Cell, down: boolean) {
  const missingLeft = isMissing(left)
  const missingRight = isMissing(right)
  if (missingLeft || missingRight) return Number(missingLeft) - Number(missingRight)
  const order = typeof left === 'number' && typeof right === 'number'
    ? Number(left > right) - Number(left < right)
    : String(left).localeCompare(String(right))
  return down ? -order : order
}

const CELL = 'h-ui-row whitespace-nowrap border-b border-line px-ui-field-x align-middle'
const STICKY = 'sticky start-0 z-10'

/** A sortable table. Rows stay owned by its caller. */
export function DataTable<Row>(props: DataTableProps<Row>) {
  const { label, columns, rows, rowId, rowKind, sort, select, readOnly, onOpenRow,
    cap, total, loading, empty, error, onRetry, outOfDate } = props
  const [localSort, setLocalSort] = useState<SortBy>(null)
  const by = sort ? sort.by : localSort
  const orderBy = columns.find(column => column.id === by?.columnId)
  const totalRows = useMemo(() => rows.filter(row => rowKind?.(row) === 'total'), [rows, rowKind])
  const regularRows = useMemo(() => rows.filter(row => rowKind?.(row) !== 'total'), [rows, rowKind])
  const shown = useMemo(() => {
    const ordered = orderBy && by ? [...regularRows].sort((left, right) =>
      compare(orderBy.value(left), orderBy.value(right), by.down),
    ) : regularRows
    return [...ordered.slice(0, Math.min(cap ?? ROW_CAP, ROW_CAP)), ...totalRows]
  }, [by, cap, orderBy, regularRows, totalRows])
  const rowCount = total ?? regularRows.length
  const shownCount = shown.length - totalRows.length
  const columnCount = columns.length + Number(!!select) + Number(!!onOpenRow)
  const id = useId()
  const captionId = `${id}-label`
  const staleId = `${id}-stale`
  const readOnlyId = `${id}-read-only`
  const describedBy = [outOfDate && staleId, readOnly && readOnlyId].filter(Boolean).join(' ') || undefined
  const scroller = useRef<HTMLDivElement>(null)
  const estimateSize = () => Number.parseFloat(scroller.current
    ? getComputedStyle(scroller.current).getPropertyValue('--ui-row')
    : '') || 1
  const virtual = shown.length > VIEW_ROWS
  const viewport = useVirtualizer({
    count: shown.length,
    enabled: virtual,
    getScrollElement: () => scroller.current,
    getItemKey: index => rowId(shown[index]),
    estimateSize,
    // An unmeasured container still draws a small initial window. Hidden
    // containers get a real window on the first nonzero ResizeObserver report.
    initialRect: { width: 0, height: 1 },
    observeElementRect: (instance, notify) => observeElementRect(instance, rect => {
      if (rect.height) notify(rect)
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
    const tint = kind === 'different' ? 'bg-attention-tint' : selected.has(key) ? 'bg-chosen-tint' : ''
    return (
      <tr aria-rowindex={index + 2} className={kind === 'total' ? 'font-semibold' : undefined}
        data-index={index} key={key} ref={virtual ? viewport.measureElement : undefined}>
        {select && <td className={`${CELL} ${tint}`}>
          {kind !== 'total' && <input aria-label={words.select(rowLabel)} className="ui-focus"
            checked={selected.has(key)} onChange={() => toggleRow(key)} type={select.several ? 'checkbox' : 'radio'} />}
        </td>}
        {columns.map((column, columnIndex) => {
          const value = column.value(row)
          const reason = isMissing(value) ? (column.missingReason?.(row) ?? words.notCalculated) : undefined
          const content = isMissing(value)
            ? <span title={reason}><span aria-hidden="true">{words.missing}</span><span className="sr-only">{reason}</span></span>
            : column.show ? column.show(row) : String(value)
          const background = tint || (column.current ? 'bg-chosen-tint' : 'bg-bg')
          return (
            <td className={`${CELL} ${background} ${columnIndex === 0 && !select ? STICKY : ''} ${column.align === 'end' ? 'text-end tabular-nums' : ''}`}
              data-current={column.current ? '' : undefined} key={column.id}>
              {content}
              {columnIndex === 0 && kind === 'different' && <span className="ms-2 text-ui-small text-attention">{words.different}</span>}
              {column.edit?.fault?.(row) && <div className="text-ui-small text-failed" role="alert">{column.edit.fault(row)}</div>}
            </td>
          )
        })}
        {onOpenRow && <td className={`${CELL} ${tint}`}>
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
      {shown.length === 0 && !loading && !error && <div className="flex flex-wrap items-center gap-2">
        <p>{empty.text}</p>
        {empty.action && <Button {...empty.action} />}
        {empty.second && <Button {...empty.second} />}
      </div>}
      {shownCount < rowCount && shown.length > 0 &&
        <p className="mb-2 text-ui-small text-ink-700">{words.rowCount(shownCount, rowCount)}</p>}
      {shown.length > 0 && <div className="max-h-[calc(var(--ui-row)*12)] overflow-auto" ref={scroller}>
        <table aria-describedby={describedBy} aria-labelledby={captionId}
          aria-rowcount={rowCount + totalRows.length + 1} className="w-full border-separate border-spacing-0">
          <caption className="sr-only" id={captionId}>{label}</caption>
          <thead className="sticky top-0 z-20 bg-bg">
            <tr aria-rowindex={1}>
              {select && <th aria-label={words.selection} className={`${CELL} ${STICKY} bg-bg`} scope="col">
                {select.several && <input aria-label={words.selectVisible} className="ui-focus"
                  checked={allShownSelected} onChange={toggleShown} type="checkbox" />}
              </th>}
              {columns.map((column, index) => (
                <th aria-sort={column.id === by?.columnId ? (by.down ? 'descending' : 'ascending') : undefined}
                  className={`${CELL} ${index === 0 && !select ? STICKY : ''} ${column.current ? 'bg-chosen-tint' : 'bg-bg'} ${column.align === 'end' ? 'text-end' : 'text-start'} font-semibold`}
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
    </section>
  )
}
