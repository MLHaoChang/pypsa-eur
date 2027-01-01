// SPDX-License-Identifier: MIT
import { useId, useRef, useState, type MouseEvent } from 'react'
import { useQuery } from '@tanstack/react-query'
import {
  exportReport, getEvidenceHash, getReport, getReportCapabilities, listReports,
  reportErrorMessage, type ExportFormat, type ReportDocument,
} from '../../../../api/reports'
import { useUIStore } from '../../../../store/uiStore'
import { reportViewWords as w } from '../../../../texts/pages/reportView'
import { Button } from '../../../../ui/Button'
import { SelectBox } from '../../../../ui/Choice'
import { Heading } from '../../../../ui/Heading'
import { downloadExport, REPORT_CAPABILITIES_KEY, REPORT_DOC_KEY } from '../../../reports/ReportViewer'
import { recentReportVersions, reportHasOlderVersions, REPORT_VERSION_LIMIT_NOTICE } from '../../../reports/VersionDiffView'
import { REPORT_EVIDENCE_HASH_KEY, REPORTS_LIST_KEY } from '../../../reports/useReportJob'
import { isOpenReportProject } from '../new/reportAccess'
import { VersionCompare } from '../versions/VersionCompare'
import { auditedNumbers, ReportSection } from './ReportSection'

export interface ReportViewProps {
  projectId: string
  reportId: string
  version?: number
  onBack: () => void
  onVersion: (version: number) => void
}

function jumpToNumber(event: MouseEvent<HTMLAnchorElement>, id: string, value: string) {
  const section = document.getElementById(id)
  const mark = Array.from(section?.querySelectorAll<HTMLElement>('mark.report-unverified') ?? [])
    .find(element => element.textContent === value)
  if (!mark) return
  event.preventDefault()
  mark.focus()
  mark.scrollIntoView?.({ block: 'center' })
}

function ReportBody({ project, report, historical }: {
  project: string
  report: ReportDocument
  historical: boolean
}) {
  const base = useId()
  const sections = Array.isArray(report.sections)
    ? report.sections.filter(section => section && typeof section === 'object').map((section, i) => ({
      section, id: `${base}-report-section-${i}`,
    }))
    : []
  if (sections.length === 0) return <p>{w.empty}</p>
  const numbers = sections.flatMap(({ section, id }) => auditedNumbers(section).unverified.map(value => ({ id, value })))
  return <div className="grid min-w-0 gap-ui-card">
    {numbers.length > 0 && <aside className="border border-line p-ui-card">
      <p className="font-semibold">{w.unverified(numbers.length)}</p>
      <ul className="flex flex-wrap gap-ui-field-x">
        {numbers.map(({ id, value }) => <li key={`${id}-${value}`}>
          <a className="ui-focus underline" href={`#${id}`} onClick={event => jumpToNumber(event, id, value)}>{value}</a>
        </li>)}
      </ul>
    </aside>}
    <nav aria-label={w.contents} className="grid gap-ui-field-x">
      <Heading level={2} text={w.contents} />
      <ul className="flex flex-wrap gap-x-ui-card gap-y-2">
        {sections.map(({ section, id }) => <li className="min-w-0 break-words" key={id}>
          <a className="ui-focus underline" href={`#${id}`}>{typeof section.heading === 'string' && section.heading ? section.heading : w.section}</a>
        </li>)}
      </ul>
    </nav>
    {sections.map(({ section, id }) =>
      <ReportSection section={section} id={id} key={id} project={project} report={report} historical={historical} />,
    )}
  </div>
}

function ReportActions({ projectId, report, latest, availableVersions, hasOlderVersions, onVersion, historical }: {
  projectId: string
  report: ReportDocument
  latest: number
  availableVersions?: number[]
  hasOlderVersions?: boolean
  onVersion: ReportViewProps['onVersion']
  historical: boolean
}) {
  const [compare, setCompare] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string>()
  const inFlight = useRef(false)
  const capabilities = useQuery({
    queryKey: REPORT_CAPABILITIES_KEY(projectId), queryFn: () => getReportCapabilities(projectId), retry: false,
  })
  const versions = recentReportVersions(latest, availableVersions)
  const versionOptions = versions.map(version => ({ id: String(version), label: w.version(version) }))

  async function download(format: ExportFormat) {
    if (inFlight.current) return
    inFlight.current = true
    setBusy(true)
    setError(undefined)
    try {
      const upload = await exportReport(projectId, report.report_id, { version: report.version, format })
      downloadExport(projectId, upload)
    } catch (error) {
      setError(reportErrorMessage(error, w.exportError))
    } finally {
      inFlight.current = false
      setBusy(false)
    }
  }

  return <div className="grid min-w-0 gap-ui-field-x">
    <div className="flex flex-wrap items-center gap-ui-field-x">
      {versions.length > 1 && <>
        <SelectBox label={w.versions} options={versionOptions} value={String(report.version)} onChange={value => onVersion(Number(value))} />
        <Button label={w.compare} expanded={compare} onClick={() => setCompare(!compare)} />
      </>}
      <div role="group" aria-label={w.downloads} className="flex flex-wrap items-center gap-ui-field-x">
        <Button label={w.word} disabled={busy ? w.busy : undefined} onClick={() => { void download('docx') }} />
        {capabilities.data?.pdf === true &&
          <Button label={w.pdf} disabled={busy ? w.busy : undefined} onClick={() => { void download('pdf') }} />}
        {historical && <p className="basis-full text-ui-small text-ink-600">{w.downloadFigureHistory}</p>}
      </div>
    </div>
    {reportHasOlderVersions(latest, availableVersions, hasOlderVersions) && <p className="text-ui-small text-ink-600">{REPORT_VERSION_LIMIT_NOTICE}</p>}
    {error && <p role="alert" className="text-ui text-failed">{error}</p>}
    {compare && <VersionCompare projectId={projectId} reportId={report.report_id} a={versions[1] ?? latest} b={versions[0] ?? latest}
      availableVersions={availableVersions} hasOlderVersions={hasOlderVersions} />}
  </div>
}

export function ReportView({ projectId, reportId, version, onBack, onVersion }: ReportViewProps) {
  const openHere = useUIStore(state => isOpenReportProject(projectId, state))
  const document = useQuery({
    queryKey: REPORT_DOC_KEY(projectId, reportId, version ?? null),
    queryFn: () => getReport(projectId, reportId, version), retry: false,
  })
  const list = useQuery({
    queryKey: REPORTS_LIST_KEY(projectId), queryFn: () => listReports(projectId), retry: false,
  })
  const evidence = useQuery({
    queryKey: REPORT_EVIDENCE_HASH_KEY(projectId), queryFn: () => getEvidenceHash(projectId), enabled: openHere, retry: false,
  })
  const answer = document.data
  const report = answer?.report_id === reportId
    && Number.isSafeInteger(answer.version) && answer.version > 0
    && (version == null || answer.version === version) ? answer : undefined
  const meta = Array.isArray(list.data) ? list.data.find(item => item?.report_id === reportId) : undefined
  const listed = meta?.latest_version
  const latest = listed && Number.isSafeInteger(listed) && listed > 0
    ? Math.max(listed, report?.version ?? 0) : report?.version ?? 1
  const historical = report != null && (report.version < latest || (version != null && !listed))
  const liveHash = openHere && evidence.isSuccess && !evidence.isFetching ? evidence.data.evidence_hash : undefined
  const storedHash = report?.evidence_hash
  const freshness = typeof storedHash !== 'string' || !storedHash.trim() || typeof liveHash !== 'string' || !liveHash.trim()
    ? w.inputsUnknown : storedHash === liveHash ? w.inputsMatch : w.inputsChanged
  const reportKey = JSON.stringify([projectId, reportId, report?.version])
  const observedDate = report && typeof report.created_at === 'string' ? new Date(report.created_at) : undefined
  const validDate = observedDate && Number.isFinite(observedDate.getTime())

  return <article className="grid min-w-0 gap-ui-card text-text">
    <Heading level={1} text={typeof report?.title === 'string' && report.title ? report.title : w.title}
      aside={<Button label={w.back} onClick={onBack} />} />
    {document.isPending ? <p role="status">{w.loading}</p>
      : document.isError || !report ? <div className="flex flex-wrap items-center gap-ui-field-x">
        <p role="alert" className="text-failed">{reportErrorMessage(document.error, w.couldNotRead)}</p>
        <Button label={w.retry} onClick={() => { void document.refetch() }} />
      </div>
      : <>
        <div className="flex flex-wrap items-baseline gap-x-ui-card gap-y-1 text-ui text-ink-600">
          <span>{w.version(report.version)}</span>
          {validDate ? <time dateTime={report.created_at}>{observedDate.toLocaleString()}</time> : <span>{w.dateUnknown}</span>}
          <span>{freshness}</span>
        </div>
        <ReportActions key={reportKey} projectId={projectId} report={report} latest={latest}
          availableVersions={meta?.available_versions} hasOlderVersions={meta?.has_older_versions}
          onVersion={onVersion} historical={historical} />
        <ReportBody key={reportKey} project={projectId} report={report}
          historical={historical} />
      </>}
  </article>
}
