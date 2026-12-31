// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { useMemo, useRef, useState } from 'react'
import { measureElement, observeElementRect, useVirtualizer } from '@tanstack/react-virtual'
import { CHART_HEIGHT } from '../../../components/charts/chartTheme'
import { timeWords as words } from '../../../texts/parts/seriesOverTime'
import { guardCell, serialiseTsv } from '../../../utils/clipboardTsv'
import type { Series } from '../../../utils/seriesViews'
import { Button } from '../../Button'

export function SeriesTable({ label, xLabel, unit, sources, formatX, onClose }: {
  label: string
  xLabel: string
  unit: string
  sources: readonly { label: string; data: Series }[]
  formatX: (time: number) => string
  onClose: () => void
}) {
  const scroll = useRef<HTMLDivElement>(null)
  const [status, setStatus] = useState<'copied' | 'copyError'>()
  const rowSize = useRef(CHART_HEIGHT.sm / 4)
  const ends = useMemo(() => {
    let end = 0
    return sources.map(source => (end += source.data.t.length))
  }, [sources])
  const count = ends[ends.length - 1] ?? 0
  const isVirtual = count > 24
  const items = useVirtualizer({
    count,
    enabled: isVirtual,
    getScrollElement: () => scroll.current,
    initialRect: { width: 0, height: CHART_HEIGHT.md },
    estimateSize: () => rowSize.current,
    observeElementRect: (instance, notify) => observeElementRect(instance, rect => {
      if (!rect.height || !instance.scrollElement) return
      const measured = Number.parseFloat(getComputedStyle(instance.scrollElement).getPropertyValue('--ui-row'))
      if (measured > 0 && measured !== rowSize.current) {
        rowSize.current = measured
        instance.measure()
      }
      notify(rect)
    }),
    measureElement: (element, entry, instance) => measureElement(element, entry, instance) || rowSize.current,
  })
  const nearest = (index: number) => {
    const i = ends.findIndex(end => end > index)
    const source = sources[i]
    const step = index - (ends[i - 1] ?? 0)
    return { label: source.label, time: source.data.t[step], value: source.data.v[step], duration: source.data.hours?.[step] }
  }
  const hasDuration = sources.some(source => source.data.hours !== undefined)
  const headers = [words.series, xLabel, `${words.value} (${unit})`, ...(hasDuration ? [`${words.duration} (h)`] : [])]
  const copy = async () => {
    setStatus(undefined)
    try {
      const rows = Array.from({ length: count }, (_, i) => {
        const { label, time, value, duration } = nearest(i)
        return [guardCell(label.replace(/[\t\r\n]/g, ' '), true), formatX(time), value === null ? '' : String(value),
          ...(hasDuration ? [duration === undefined ? '' : String(duration)] : [])]
      })
      await navigator.clipboard.writeText(serialiseTsv([headers, ...rows]))
      setStatus('copied')
    } catch { setStatus('copyError') }
  }
  const row = (index: number) => {
    const row = nearest(index)
    return <tr key={index} aria-rowindex={index + 2} data-index={index}
      ref={isVirtual ? items.measureElement : undefined} className="h-ui-row border-b border-line">
      <th scope="row" className="px-ui-field-x text-start font-normal">{row.label}</th>
      <td className="px-ui-field-x text-right">{formatX(row.time)}</td>
      <td className="px-ui-field-x text-right">{row.value === null ? words.unknown : row.value}</td>
      {hasDuration && <td className="px-ui-field-x text-right">{row.duration ?? words.unknown}</td>}
    </tr>
  }
  const visible = items.getVirtualItems()
  const spacer = (height: number) => height > 0 && <tr aria-hidden><td className="p-0" colSpan={headers.length} style={{ height }} /></tr>
  return <div className="grid gap-2">
    <div className="flex flex-wrap items-center gap-2">
      <Button label={words.copy} onClick={() => void copy()} />
      <Button label={words.hide} onClick={onClose} />
      {status && <span role="status">{words[status]}</span>}
    </div>
    <div ref={scroll} tabIndex={0} aria-label={label} className="ui-focus max-h-[calc(var(--ui-row)*8)] overflow-auto">
      <table aria-label={label} aria-rowcount={count + 1} className="w-full border-separate border-spacing-0 text-ui-table tabular-nums">
        <thead className="sticky top-0 bg-bg"><tr aria-rowindex={1}>
          {headers.map((heading, index) => <th key={heading} scope="col"
            className={`border-b border-control px-ui-field-x py-2 ${index ? 'text-right' : 'text-start'}`}>{heading}</th>)}
        </tr></thead>
        <tbody>
          {isVirtual ? <>
            {spacer(visible[0]?.start ?? 0)}
            {visible.map(item => row(item.index))}
            {spacer(items.getTotalSize() - (visible[visible.length - 1]?.end ?? 0))}
          </> : Array.from({ length: count }, (_, i) => row(i))}
        </tbody>
      </table>
    </div>
  </div>
}
