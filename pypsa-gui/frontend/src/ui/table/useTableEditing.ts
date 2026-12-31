// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { useEffect, useLayoutEffect, useMemo, useRef, useState, type KeyboardEvent } from 'react'
import { tableText as words } from '../../texts/parts/table'
import { parseTsv, resolvePasteShape, serialiseTsv, unguardCell } from '../../utils/clipboardTsv'
import type { CellEdit, Column, DataTableProps } from '../contracts'
import { clipboardText, editorText, validateCell } from './tableClipboard'

type Position = Pick<CellEdit, 'rowId' | 'columnId'>
type Draft = CellEdit & { fault?: string }
const CONFIRM_ABOVE = 200
const sameCell = (a: Position | null, b: Position) => a?.rowId === b.rowId && a.columnId === b.columnId
const directions: Record<string, readonly [number, number]> = {
  ArrowUp: [-1, 0], ArrowDown: [1, 0], ArrowLeft: [0, -1], ArrowRight: [0, 1],
}

export function useTableEditing<Row>(
  { columns, rowId, rowKind, select, onEdit, readOnly }: DataTableProps<Row>,
  ordered: readonly Row[],
  shown: readonly Row[],
  regularCount: number,
) {
  const scroller = useRef<HTMLDivElement>(null)
  const [cursor, setCursor] = useState<Position | null>(null)
  const [anchor, setAnchor] = useState<Position | null>(null)
  const [draft, setDraft] = useState<Draft | null>(null)
  const [notice, setNotice] = useState<string>()
  const [copied, setCopied] = useState(false)
  const [pending, setPending] = useState<{ edits: CellEdit[]; count: number } | null>(null)
  const [headers, setHeaders] = useState(false)
  const requestFocus = useRef(false)
  const indices = useMemo(() => new Map(shown.map((row, index) => [rowId(row), index])), [shown, rowId])
  const valid = (pos: Position) => indices.has(pos.rowId) && columns.some(column => column.id === pos.columnId)
  const active = cursor && valid(cursor) ? cursor
    : shown.length && columns.length ? { rowId: rowId(shown[0]), columnId: columns[0].id } : null
  const activeRow = active ? indices.get(active.rowId)! : -1
  const activeColumn = active ? columns.findIndex(column => column.id === active.columnId) : -1
  const anchorRow = anchor && valid(anchor) ? indices.get(anchor.rowId)! : activeRow
  const anchorColumn = anchor && valid(anchor) ? columns.findIndex(column => column.id === anchor.columnId) : activeColumn
  const rowStart = Math.min(activeRow, anchorRow)
  const rowEnd = Math.max(activeRow, anchorRow)
  const columnStart = Math.min(activeColumn, anchorColumn)
  const columnEnd = Math.max(activeColumn, anchorColumn)
  const ranged = !!anchor && (rowStart !== rowEnd || columnStart !== columnEnd)

  useLayoutEffect(() => {
    if (!requestFocus.current) return
    requestFocus.current = false
    scroller.current?.querySelector<HTMLElement>('[data-table-cell][tabindex="0"]')?.focus()
  })

  const move = (position: Position, extend = false) => {
    const extendRegular = extend && activeRow < regularCount
    const rowIndex = indices.get(position.rowId)
    if (extendRegular && rowIndex !== undefined && rowIndex >= regularCount) return
    requestFocus.current = true
    setAnchor(extendRegular ? anchor ?? active : null)
    setCursor(position)
  }
  const focusCell = (position: Position) => {
    if (sameCell(active, position)) return
    setCursor(position)
    setAnchor(null)
  }
  const locked = (row: Row, column: Column<Row>) => {
    const can = column.edit?.can?.(row)
    return readOnly || (!column.edit || rowKind?.(row) === 'total' ? words.readOnly : can === true ? undefined : can)
  }
  const enter = (row: Row, column: Column<Row>, seed?: string) => {
    const reason = locked(row, column)
    if (reason || !column.edit) {
      setNotice(reason)
      return
    }
    setNotice(undefined)
    setDraft({
      rowId: rowId(row), columnId: column.id,
      text: seed ?? editorText(column.value(row), column.edit.input),
    })
  }
  const navigate = (event: KeyboardEvent<HTMLTableCellElement>, row: Row, column: Column<Row>, index: number, columnIndex: number) => {
    if (event.target !== event.currentTarget || event.nativeEvent.isComposing) return
    const direction = directions[event.key]
    if (direction && !event.ctrlKey && !event.metaKey && !event.altKey) {
      event.preventDefault()
      const nextRow = shown[Math.max(0, Math.min(index + direction[0], shown.length - 1))]
      const nextColumn = columns[Math.max(0, Math.min(columnIndex + direction[1], columns.length - 1))]
      move({ rowId: rowId(nextRow), columnId: nextColumn.id }, event.shiftKey)
    } else if (event.key === 'Escape' && ranged) {
      event.preventDefault()
      setAnchor(null)
    } else if (event.key === 'Enter' || (event.key.length === 1 && !event.ctrlKey && !event.metaKey && !event.altKey)) {
      event.preventDefault()
      enter(row, column, event.key === 'Enter' ? undefined : event.key)
    }
  }

  const cancel = () => {
    if (draft) move(draft)
    setDraft(null)
  }
  const commit = (row: Row, column: Column<Row>, index: number, columnIndex: number, key?: string, backwards = false) => {
    if (!draft || !column.edit) return
    const fault = locked(row, column) || validateCell(column.edit.input, draft.text)
    if (fault) {
      setDraft({ ...draft, fault })
      return
    }
    if (editorText(column.value(row), column.edit.input) !== draft.text) {
      onEdit?.([{ rowId: draft.rowId, columnId: draft.columnId, text: draft.text }])
    }
    setDraft(null)
    if (!key) return
    const nextRow = key === 'Enter' ? shown[Math.min(index + 1, shown.length - 1)] : row
    const nextColumn = key === 'Tab'
      ? columns[Math.max(0, Math.min(columnIndex + (backwards ? -1 : 1), columns.length - 1))]
      : column
    move({ rowId: rowId(nextRow), columnId: nextColumn.id })
  }

  const validateBatch = (edits: CellEdit[]) => {
    const byId = new Map(ordered.map(row => [rowId(row), row]))
    const changes: CellEdit[] = []
    for (const edit of edits) {
      const row = byId.get(edit.rowId)
      const column = columns.find(candidate => candidate.id === edit.columnId)
      if (row === undefined || !column) {
        setNotice(words.noLongerAvailable)
        return
      }
      const fault = locked(row, column) || (column.edit && validateCell(column.edit.input, edit.text))
      if (fault || !column.edit) {
        setNotice(fault || words.readOnly)
        return
      }
      if (edit.text !== editorText(column.value(row), column.edit.input)) changes.push(edit)
    }
    return changes
  }

  const checked = useMemo(() => {
    if (!select?.ids.length) return []
    const ids = new Set(select.ids)
    return ordered.filter(row => ids.has(rowId(row)))
  }, [ordered, rowId, select?.ids])
  const hasSelection = ranged || checked.length > 0
  const copyTsv = (wholeTable: boolean) => {
    const copyRows = ranged ? shown.slice(rowStart, rowEnd + 1) : checked.length ? checked : wholeTable ? shown : [shown[activeRow]]
    const copyColumns = ranged ? columns.slice(columnStart, columnEnd + 1) : checked.length || wholeTable ? columns : [columns[activeColumn]]
    const matrix = copyRows.map(row => copyColumns.map(column => clipboardText(column.value(row))))
    if (headers) matrix.unshift(copyColumns.map(column => clipboardText(column.unit ? `${column.label} (${column.unit})` : column.label)))
    return serialiseTsv(matrix)
  }
  const copyTable = async () => {
    setNotice(undefined)
    setCopied(false)
    try {
      await navigator.clipboard.writeText(copyTsv(true))
      setCopied(true)
    } catch {
      setNotice(words.copyFailed)
    }
  }

  const clipboard = useRef({ copy: (_event: ClipboardEvent) => {}, paste: (_event: ClipboardEvent) => {} })
  clipboard.current = {
    copy(event) {
      if (!active || draft || !event.clipboardData) return
      event.preventDefault()
      event.clipboardData.setData('text/plain', copyTsv(false))
    },
    paste(event) {
      if (!active || draft || pending || !event.clipboardData || !onEdit) return
      event.preventDefault()
      setNotice(undefined)
      if (readOnly) { setNotice(readOnly); return }
      const matrix = parseTsv(event.clipboardData.getData('text/plain'))
      const start = ranged ? columnStart : activeColumn
      const targets = ranged ? shown.slice(rowStart, Math.min(rowEnd + 1, regularCount))
        : checked.length ? checked : shown.slice(activeRow, Math.min(activeRow + matrix.length, regularCount))
      const width = ranged ? columnEnd - start + 1 : columns.length - start
      const shape = resolvePasteShape(matrix, targets.length, width)
      if (shape.kind === 'reject') { setNotice(shape.message); return }
      if (!targets.length || (ranged && rowEnd >= regularCount)) { setNotice(words.readOnly); return }
      const edits = targets.flatMap((row, index) => {
        const values = shape.kind === 'fill' ? Array(ranged ? width : 1).fill(shape.value) as string[]
          : shape.kind === 'rowwise' ? [shape.values[index]] : shape.matrix[index]
        return values.map((text, offset) => {
          const column = columns[start + offset]
          const type = column.edit?.input.type
          return { rowId: rowId(row), columnId: column.id, text: unguardCell(text, type !== 'number' && type !== 'yesNo') }
        })
      })
      const changes = validateBatch(edits)
      if (!changes?.length) return
      if (edits.length > CONFIRM_ABOVE) setPending({ edits, count: edits.length })
      else onEdit(changes)
    },
  }

  useEffect(() => {
    if (!onEdit) return
    // WKWebView sends clipboard events to the document body when a grid cell
    // is focused. Native editors keep their own clipboard behaviour.
    const scoped = (event: ClipboardEvent) => {
      const focused = document.activeElement
      if (focused?.hasAttribute('data-table-cell') && scroller.current?.contains(focused)) {
        if (event.type === 'copy') clipboard.current.copy(event)
        else clipboard.current.paste(event)
      }
    }
    document.addEventListener('copy', scoped)
    document.addEventListener('paste', scoped)
    return () => {
      document.removeEventListener('copy', scoped)
      document.removeEventListener('paste', scoped)
    }
  }, [onEdit])

  const confirm = () => {
    if (!pending) return
    setPending(null)
    const changes = validateBatch(pending.edits)
    if (changes?.length) onEdit?.(changes)
  }

  return {
    active, activeRow, scroller, rowStart, rowEnd, columnStart, columnEnd, ranged,
    draft, setDraft, cancel, commit, locked, enter, navigate, move, focusCell,
    notice, pending, dismiss: () => setPending(null), confirm, headers, setHeaders,
    copyTable, hasSelection, copied,
  }
}
