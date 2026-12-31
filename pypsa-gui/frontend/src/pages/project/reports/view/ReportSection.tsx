// SPDX-License-Identifier: MIT
import { Component, useState, type ReactNode } from 'react'
import type { Block, Figure, ReportDocument, Section, Table } from '../../../../api/reports'
import { reportFigureUrl } from '../../../../api/reports'
import ChatMarkdown from '../../../../components/ChatMarkdown'
import { ownWord, reportViewWords as w } from '../../../../texts/pages/reportView'
import { Heading } from '../../../../ui/Heading'
import { StatusWord } from '../../../../ui/StatusWord'
import { highlightUnverified, rehypeMarkUnverified, UNVERIFIED_TITLE } from '../../../reports/highlightUnverified'
import { rehypeReportReading, REPORT_TABLE_ROWS } from './reportMarkdown'

const string = (value: unknown): value is string => typeof value === 'string'
const own = <T,>(map: Record<string, T> | null | undefined, key: unknown): T | undefined =>
  map && string(key) && Object.prototype.hasOwnProperty.call(map, key) ? map[key] : undefined
const text = (value: unknown) => string(value) ? value : ''

export function auditedNumbers(section: Section) {
  const audit = section.audit
  const unverified = Array.isArray(audit?.unverified) ? [...new Set(audit.unverified.filter(value => string(value) && value.trim()))] : []
  const verified = Array.isArray(audit?.verified) && audit.verified.some(value => value && string(value.text) && value.text !== '')
  return { unverified, checked: unverified.length > 0 || verified }
}

function PartUnavailable() {
  return <p className="text-ui text-ink-600">{w.unsupported}</p>
}

class ReadPartBoundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false }

  static getDerivedStateFromError() { return { failed: true } }

  render() {
    return this.state.failed ? <PartUnavailable /> : this.props.children
  }
}

function ReportMarkdown({ md, unverified }: { md: string; unverified: readonly string[] }) {
  return <ChatMarkdown rehypePlugins={[[rehypeMarkUnverified, unverified], rehypeReportReading]}>{md}</ChatMarkdown>
}

function ReportText({ value, unverified }: { value: string; unverified: readonly string[] }) {
  return highlightUnverified(value, unverified).map((part, index) => part.unverified
    ? <mark key={index} className="report-unverified ui-focus bg-attention-tint text-attention"
      tabIndex={-1} title={UNVERIFIED_TITLE} aria-label={w.unverifiedLabel(part.text)}>{part.text}</mark>
    : part.text)
}

function structuredNumbers(section: Section, unverified: readonly string[]) {
  // Native audit entries refer to prose. A withheld statement leaves an audit
  // entry without visible prose, so do not assign it to an unrelated field.
  if (!unverified.length || text(section.note).includes(
    "statement(s) withheld: each quoted a number that is not among this section's admitted facts.",
  )) return []
  const prose = new Set<string>()
  for (const block of Array.isArray(section.blocks) ? section.blocks : []) {
    const parts = block?.type === 'paragraph' ? [block.md]
      : block?.type === 'bullets' && Array.isArray(block.items) ? block.items : []
    for (const part of parts.filter(string)) {
      for (const match of highlightUnverified(part, unverified)) {
        if (match.unverified) prose.add(match.text)
      }
    }
  }
  return unverified.filter(value => !prose.has(value.trim()))
}

function TableBlock({ table, caption }: { table: Table; caption: string }) {
  if (!Array.isArray(table.columns) || !table.columns.every(string) || !Array.isArray(table.rows)) return <PartUnavailable />
  const right = new Set(Array.isArray(table.right_columns) ? table.right_columns : [])
  return <div className="min-w-0">
    <div role="region" aria-label={caption} tabIndex={0} className="ui-focus min-w-0 overflow-x-auto">
      <table className="min-w-full border-collapse text-left text-ui-table">
        <caption className="mb-2 break-words text-left font-semibold">{caption}</caption>
        <thead>
          <tr>{table.columns.map((column, index) =>
            <th key={index} scope="col" className={`min-w-ui-unit whitespace-normal break-words border-b border-line p-ui-tag-x ${right.has(index) ? 'text-right' : ''}`}>{column}</th>,
          )}</tr>
        </thead>
        <tbody>
          {table.rows.slice(0, REPORT_TABLE_ROWS).map((row, index) => Array.isArray(row)
            ? <tr key={index}>{table.columns.map((_, col) =>
              <td key={col} className={`whitespace-pre-wrap break-words border-b border-line p-ui-tag-x ${right.has(col) && row[col] !== '—' ? 'text-right tabular-nums' : ''}`}>
                {text(row[col])}
              </td>,
            )}</tr>
            : <tr key={index}><td className="border-b border-line p-ui-tag-x" colSpan={Math.max(table.columns.length, 1)}>{w.unsupported}</td></tr>)}
        </tbody>
      </table>
    </div>
    {table.rows.length > REPORT_TABLE_ROWS && <p className="text-ui-small text-ink-600">{w.rowsLeft(table.rows.length - REPORT_TABLE_ROWS)}</p>}
  </div>
}

function FigureBlock({ project, report, figure, caption, historical }: {
  project: string
  report: ReportDocument
  figure?: Figure
  caption: string
  historical: boolean
}) {
  const [failed, setFailed] = useState(false)
  return <figure className="grid min-w-0 gap-2">
    {failed || !figure || !string(figure.figure_id) || !figure.figure_id
      ? <p className="text-ui text-ink-600">{failed ? w.figureError : w.figureMissing}</p>
      : <img className="max-w-full" loading="lazy" src={reportFigureUrl(project, report.report_id, figure.figure_id)}
        alt={caption || w.figure} onError={() => setFailed(true)} />}
    {(caption || historical) && <figcaption className="grid gap-1 break-words text-ui-small text-ink-600">
      {caption && <span>{caption}</span>}
      {historical && <p>{w.figureHistory(report.version)}</p>}
    </figcaption>}
  </figure>
}

function ReadBlock({ block, report, project, unverified, structured, historical }: {
  block: Block
  report: ReportDocument
  project: string
  unverified: readonly string[]
  structured: readonly string[]
  historical: boolean
}) {
  switch (block?.type) {
    case 'paragraph':
      return string(block.md) ? <ReportMarkdown md={block.md} unverified={unverified} /> : <PartUnavailable />
    case 'bullets':
      return Array.isArray(block.items) && block.items.every(string)
        ? <ReportMarkdown md={block.items.map(item => `- ${item.replace(/\n/g, '\n  ')}`).join('\n')} unverified={unverified} />
        : <PartUnavailable />
    case 'field':
      return string(block.key) && string(block.value) ? <dl className="break-words text-ui">
        <dt className="font-semibold"><ReportText value={block.key} unverified={structured} /></dt>
        <dd className="whitespace-pre-wrap"><ReportText value={block.value} unverified={structured} /></dd>
      </dl> : <PartUnavailable />
    case 'callout':
      return string(block.kind) && Object.prototype.hasOwnProperty.call(w.callouts, block.kind) && string(block.text)
        ? <aside className="break-words border-l border-line pl-ui-field-x text-ui">
          <p className="font-semibold">{w.callouts[block.kind]}</p>
          <p className="whitespace-pre-wrap"><ReportText value={block.text} unverified={structured} /></p>
        </aside> : <PartUnavailable />
    case 'table_ref': {
      const table = own(report.tables, block.table_id)
      if (!table) return <p>{w.tableMissing}</p>
      return <TableBlock table={table} caption={text(block.caption) || text(table.caption) || w.table} />
    }
    case 'figure_ref': {
      const figure = own(report.figures, block.figure_id)
      return <FigureBlock project={project} report={report} figure={figure} historical={historical}
        caption={text(block.caption) || text(figure?.caption)} />
    }
    default:
      return <PartUnavailable />
  }
}

export function ReportSection({ section, id, project, report, historical }: {
  section: Section
  id: string
  project: string
  report: ReportDocument
  historical: boolean
}) {
  const { unverified, checked } = auditedNumbers(section)
  const structured = structuredNumbers(section, unverified)
  const status = ownWord(w.status, section.status, w.statusUnknown)
  return <section id={id} aria-labelledby={`${id}-heading`} tabIndex={-1}
    className="ui-focus grid min-w-0 gap-ui-field-x border-t border-line pt-ui-card">
    <Heading id={`${id}-heading`} text={text(section.heading) || w.section} level={2} />
    <p className="text-ui-small text-ink-600">{ownWord(w.source, section.source, w.sourceUnknown)}</p>
    {status && <p><StatusWord kind="attention" word={status} /></p>}
    {!checked && <p className="text-ui-small text-ink-600">{w.notChecked}</p>}
    {string(section.note) && section.note !== '' && <p className="whitespace-pre-wrap break-words text-ui">{section.note}</p>}
    {Array.isArray(section.blocks) ? section.blocks.map((block, i) => <ReadPartBoundary key={i}>
      <ReadBlock block={block} report={report} project={project} unverified={unverified} structured={structured} historical={historical} />
    </ReadPartBoundary>) : <PartUnavailable />}
  </section>
}
