// SPDX-License-Identifier: MIT
import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { getVersionDiff, reportErrorMessage } from '../../../../api/reports'
import { ownWord, reportViewWords as w } from '../../../../texts/pages/reportView'
import { Button } from '../../../../ui/Button'
import { SelectBox } from '../../../../ui/Choice'
import { Heading } from '../../../../ui/Heading'
import { StatusWord } from '../../../../ui/StatusWord'
import { recentReportVersions, reportHasOlderVersions, REPORT_DIFF_KEY, REPORT_VERSION_LIMIT_NOTICE } from '../../../reports/VersionDiffView'

interface CompareProps {
  projectId: string
  reportId: string
  a: number
  b: number
  availableVersions?: number[]
  hasOlderVersions?: boolean
}

function VersionSelection({ projectId, reportId, a, b, availableVersions, hasOlderVersions }: CompareProps) {
  const latest = Math.max(a, b)
  const [from, setFrom] = useState(a)
  const [to, setTo] = useState(b)
  const available = recentReportVersions(latest, availableVersions)
  const effectiveFrom = availableVersions === undefined || available.includes(from) ? from : (available[1] ?? available[0] ?? from)
  const effectiveTo = availableVersions === undefined || available.includes(to) ? to : (available[0] ?? to)
  const same = effectiveFrom === effectiveTo
  const diff = useQuery({
    queryKey: REPORT_DIFF_KEY(projectId, reportId, effectiveFrom, effectiveTo),
    queryFn: () => getVersionDiff(projectId, reportId, effectiveFrom, effectiveTo),
    enabled: latest > 1 && !same,
    retry: false,
  })
  if (latest <= 1) return <p>{w.onlyOne}</p>
  const versions = available.map(version => ({ id: String(version), label: w.version(version) }))
  const sections = diff.data?.a === effectiveFrom && diff.data?.b === effectiveTo && Array.isArray(diff.data.sections)
    ? diff.data.sections : []
  return <section className="grid min-w-0 gap-ui-field-x">
    <Heading level={2} text={w.compare} />
    <div className="flex flex-wrap items-center gap-ui-field-x">
      <SelectBox label={w.compareFrom} value={String(effectiveFrom)} options={versions} onChange={value => setFrom(Number(value))} />
      <SelectBox label={w.compareWith} value={String(effectiveTo)} options={versions} onChange={value => setTo(Number(value))} />
    </div>
    {reportHasOlderVersions(latest, availableVersions, hasOlderVersions) &&
      <p className="text-ui-small text-ink-600">{REPORT_VERSION_LIMIT_NOTICE}</p>}
    {same ? <p>{w.differentVersions}</p>
      : diff.isPending ? <p role="status">{w.changesLoading}</p>
      : diff.isError ? <div className="flex flex-wrap items-center gap-ui-field-x">
        <p role="alert" className="text-failed">{reportErrorMessage(diff.error, w.diffError)}</p>
        <Button label={w.retry} onClick={() => { void diff.refetch() }} />
      </div>
        : sections.length === 0 ? <p>{w.diffEmpty}</p>
          : <div className="ui-focus min-w-0 overflow-x-auto" tabIndex={0} role="region" aria-label={w.differences}>
            <table className="min-w-full text-left text-ui-table">
              <caption className="sr-only">{w.differences}</caption>
              <thead><tr>
                <th scope="col" className="border-b border-line p-ui-tag-x">{w.section}</th>
                <th scope="col" className="border-b border-line p-ui-tag-x">{w.change}</th>
                <th scope="col" className="border-b border-line p-ui-tag-x">{w.version(effectiveFrom)}</th>
                <th scope="col" className="border-b border-line p-ui-tag-x">{w.version(effectiveTo)}</th>
              </tr></thead>
              <tbody>{sections.map((row, i) => <tr key={i}>
                <th scope="row" className="break-words border-b border-line p-ui-tag-x font-medium">
                  {typeof row?.heading === 'string' ? row.heading : w.section}
                </th>
                <td className="border-b border-line p-ui-tag-x">
                  <StatusWord kind="neutral" word={ownWord(w.changes, row?.change, w.changeUnknown)} />
                </td>
                {[row?.source_a, row?.source_b].map((source, i) => <td key={i} className="border-b border-line p-ui-tag-x">
                  {source == null ? '—' : ownWord(w.source, source, w.sourceUnknown)}
                </td>)}
              </tr>)}</tbody>
            </table>
          </div>}
  </section>
}

export function VersionCompare(props: CompareProps) {
  const valid = Number.isSafeInteger(props.a) && props.a > 0 && Number.isSafeInteger(props.b) && props.b > 0
  return valid
    ? <VersionSelection key={JSON.stringify([props.projectId, props.reportId, props.a, props.b, props.availableVersions])} {...props} />
    : <p>{w.diffEmpty}</p>
}
