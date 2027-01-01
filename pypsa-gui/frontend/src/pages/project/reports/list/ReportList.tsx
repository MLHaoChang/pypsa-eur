// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { useId, useLayoutEffect, useRef, useState, type ComponentType } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  deleteReport, exportReport, getEvidenceHash, getReportCapabilities, listReports,
  reportErrorMessage, roundTripErrorMessage, templateErrorMessage, type ExportFormat, type ReportMeta,
} from '../../../../api/reports'
import { useProjectFlow } from '../../../../hooks/useProjectFlow'
import { useUIStore } from '../../../../store/uiStore'
import { reportsText as text } from '../../../../texts/pages/reports'
import { Band } from '../../../../ui/Band'
import { Button } from '../../../../ui/Button'
import { Dialog } from '../../../../ui/Dialog'
import { ListRow } from '../../../../ui/ListRow'
import type { EmptyProps, FailedProps, LoadingProps, Status } from '../../../../ui/contracts'
import { downloadExport, REPORT_CAPABILITIES_KEY } from '../../../reports/ReportViewer'
import { REPORT_EVIDENCE_HASH_KEY, REPORTS_LIST_KEY } from '../../../reports/useReportJob'
import { NewReport } from '../new/NewReport'
import { isOpenReportProject, reportWriteReason } from '../new/reportAccess'

/** The foundation can supply the state components once task 15 ships. */
export interface ReportStates {
  Empty: ComponentType<EmptyProps>
  Failed: ComponentType<FailedProps>
  Loading: ComponentType<LoadingProps>
}

interface ReportListProps {
  projectId: string
  onOpen: (reportId: string) => void
  onEdited?: () => void
  states?: ReportStates
}

function freshness(stored: string, live: string | undefined): Status | undefined {
  if (!stored?.trim() || !live?.trim()) return { kind: 'attention', word: text.unknown }
  if (stored !== live) return { kind: 'outOfDate', word: text.changed }
}

function ReportDate({ at }: { at: string }) {
  const date = new Date(at)
  if (!Number.isFinite(date.getTime())) return <>{text.dateUnknown}</>
  return <time dateTime={at}><span aria-hidden>{date.toLocaleDateString()}</span><span className="sr-only">{date.toLocaleString(undefined, { dateStyle: 'full', timeStyle: 'long' })}</span></time>
}

function ConfirmDelete({ meta, pending, reason, error, onClose, onDelete }: {
  meta: ReportMeta
  pending: boolean
  reason: string | undefined
  error: string | null
  onClose: () => void
  onDelete: () => void
}) {
  const keep = useRef<HTMLDivElement>(null)
  useLayoutEffect(() => { keep.current?.querySelector('button')?.focus() }, [])
  return (
    <Dialog open title={text.deleteTitle} onClose={onClose}>
      <div className="grid gap-3">
        <p>{text.deleteQuestion(meta.title, meta.latest_version)}</p>
        {error && <p role="alert" className="text-failed">{error}</p>}
        <div className="flex flex-wrap gap-3">
          <div ref={keep}><Button label={text.keep} disabled={pending ? text.deleting : undefined} onClick={onClose} /></div>
          <Button label={text.deleteConfirm} disabled={reason ?? (pending ? text.deleting : undefined)} onClick={onDelete} />
        </div>
      </div>
    </Dialog>
  )
}

function ReportsForProject({ projectId, onOpen, onEdited, states }: ReportListProps) {
  const client = useQueryClient()
  const writeReason = useUIStore(s => reportWriteReason(projectId, s))
  const openHere = useUIStore(s => isOpenReportProject(projectId, s))
  const viewer = useUIStore(s => s.readOnlyReason === 'viewer')
  const flow = useProjectFlow()
  const calculation = flow.section('results')?.freshness
  const list = useQuery({ queryKey: REPORTS_LIST_KEY(projectId), queryFn: () => listReports(projectId), retry: false })
  const hash = useQuery({
    queryKey: REPORT_EVIDENCE_HASH_KEY(projectId), queryFn: () => getEvidenceHash(projectId), enabled: openHere, retry: false,
  })
  const capabilities = useQuery({
    queryKey: REPORT_CAPABILITIES_KEY(projectId), queryFn: () => getReportCapabilities(projectId), retry: false,
  })
  const evidence = openHere && hash.isSuccess && !hash.isFetching ? hash.data : undefined
  const [more, setMore] = useState<string | null>(null)
  const [deleting, setDeleting] = useState<ReportMeta | null>(null)
  const deleteSent = useRef(false)
  const downloadSent = useRef(false)
  const moreId = useId()
  const remove = useMutation({
    mutationFn: (meta: ReportMeta) => deleteReport(projectId, meta.report_id),
    onSuccess: async (out) => {
      if (!out.deleted) return
      await client.invalidateQueries({ queryKey: REPORTS_LIST_KEY(projectId) })
      setDeleting(null)
      onEdited?.()
    },
    onSettled: () => { deleteSent.current = false },
  })
  const startDelete = () => {
    if (!deleting || deleteSent.current || reportWriteReason(projectId, useUIStore.getState())) return
    deleteSent.current = true
    remove.mutate(deleting)
  }
  const download = useMutation({
    mutationFn: async ({ meta, format }: { meta: ReportMeta; format: ExportFormat }) => {
      const upload = await exportReport(projectId, meta.report_id, { version: meta.latest_version, format })
      downloadExport(projectId, upload)
    },
    onSettled: () => { downloadSent.current = false },
  })
  const startDownload = (meta: ReportMeta, format: ExportFormat) => {
    if (downloadSent.current) return
    downloadSent.current = true
    download.mutate({ meta, format })
  }
  const retry = { label: text.retry, onClick: () => { void list.refetch() } }
  const reports = (list.data ?? []).slice().sort((a, b) => (Date.parse(b.created_at) || 0) - (Date.parse(a.created_at) || 0))
  const evidenceReportId = reports.find(meta => meta.mode === 'evidence_only')?.report_id
  const error = list.isError ? reportErrorMessage(list.error, text.listFailed) : null
  return (
    <section aria-label={text.heading} className="grid gap-4 text-ui text-text">
      {viewer ? <Band kind="viewOnly" text={text.viewOnly} /> : (
        <NewReport projectId={projectId} onOpen={onOpen} onEdited={onEdited} states={states} evidenceReportId={evidenceReportId}
          result={!openHere || flow.isPending || hash.isFetching ? 'checking' :
            calculation === 'running' ? 'calculating' : calculation === 'not_run' ? 'missing' :
            flow.isError || flow.flow?.deferred || !calculation || !evidence?.sections_ok ? 'unknown' :
            calculation === 'stale' ? 'outOfDate' : calculation === 'uncompared' ? 'uncompared' : 'current'}
          onReadEvidence={() => { void flow.refetch(); void hash.refetch() }}
        />
      )}
      {list.isPending && (states ? <states.Loading state="loading" what={text.listSubject} /> : <p role="status">{text.listLoading}</p>)}
      {error && (states ? <states.Failed title={text.listFailed} cause={error} others={[retry]} /> : (
        <div role="alert"><p>{error}</p><Button {...retry} /></div>
      ))}
      {list.isSuccess && !reports.length && (states ? <states.Empty text={text.empty} /> : <p>{text.empty}</p>)}
      {reports.length > 0 && (
        <ul aria-label={text.heading}>
          {reports.map(meta => (
            <li key={meta.report_id} aria-label={meta.title} className="grid gap-2 border-b border-line pb-2">
              <ListRow title={meta.title} status={freshness(meta.evidence_hash, evidence?.evidence_hash)} onOpen={() => onOpen(meta.report_id)} />
              <div className="flex flex-wrap items-center justify-between gap-2">
                <p className="text-ui-small text-ink-600">
                  <ReportDate at={meta.created_at} /> · {text.madeFrom} · {meta.model ? text.writtenBy(meta.model) :
                    meta.mode === 'generated' ? text.modelUnknown : text.plain} · <span>{text.versions(meta.latest_version)}</span>
                </p>
                <div className="flex flex-wrap items-start gap-2">
                  <Button label={text.downloadWord} disabled={download.isPending ? text.downloading : undefined}
                    onClick={() => startDownload(meta, 'docx')} />
                  {capabilities.isSuccess && capabilities.data.pdf && (
                    <Button label={text.downloadPdf} disabled={download.isPending ? text.downloading : undefined}
                      onClick={() => startDownload(meta, 'pdf')} />
                  )}
                  {!viewer && (
                    <Button label={text.more} expanded={more === meta.report_id} controls={more === meta.report_id ? moreId : undefined}
                      onClick={() => setMore(more === meta.report_id ? null : meta.report_id)} />
                  )}
                </div>
              </div>
              {!viewer && more === meta.report_id && (
                <div id={moreId}>
                  <Button label={text.delete} disabled={writeReason ?? (remove.isPending ? text.deleting : undefined)}
                    onClick={() => { remove.reset(); setDeleting(meta) }} />
                </div>
              )}
              {download.isError && download.variables?.meta.report_id === meta.report_id &&
                <p role="alert" className="text-failed">
                  {download.variables.format === 'pdf' ? roundTripErrorMessage(download.error, text.downloadFailed) :
                    templateErrorMessage(download.error, text.downloadFailed)}
                </p>
              }
            </li>
          ))}
        </ul>
      )}
      {!viewer && deleting && (
        <ConfirmDelete meta={deleting} pending={remove.isPending} reason={writeReason}
          error={remove.isError ? reportErrorMessage(remove.error, text.deleteFailed) :
            remove.isSuccess && !remove.data.deleted ? text.deleteFailed : null}
          onClose={() => { if (!deleteSent.current) setDeleting(null) }} onDelete={startDelete} />
      )}
    </section>
  )
}

export function ReportList(props: ReportListProps) {
  return <ReportsForProject key={props.projectId} {...props} />
}
