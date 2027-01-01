// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { useEffect, useId, useRef, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { getChatHealth } from '../../../../api/chat'
import {
  createEvidenceOnlyReport, getGenerateStatus, getReport, isReportError, reportErrorMessage, reportJobErrorMessage,
  type GenerateReportOptions, type ReportJobRecord,
} from '../../../../api/reports'
import { useUIStore } from '../../../../store/uiStore'
import { reportsText as text } from '../../../../texts/pages/reports'
import { Band } from '../../../../ui/Band'
import { Button, TextLink } from '../../../../ui/Button'
import { ChoiceCard, ChoiceCards } from '../../../../ui/ChoiceCard'
import { Dialog } from '../../../../ui/Dialog'
import { Field } from '../../../../ui/Field'
import { withReturnFrom } from '../../../../layout/flowNavigation'
import { DEFAULT_SECTION_CHOICES } from '../../../reports/GenerateReportDialog'
import { isNoLlmRefusal } from '../../../reports/llmProfileLink'
import { REPORT_DOC_KEY } from '../../../reports/ReportViewer'
import { sectionTitle } from '../../../reports/ReportJobStrip'
import { REPORT_EVIDENCE_HASH_KEY, REPORT_JOB_KEY, REPORTS_LIST_KEY, useReportJob } from '../../../reports/useReportJob'
import type { ReportStates } from '../list/ReportList'
import { isOpenReportProject, reportWriteReason } from './reportAccess'

interface NewReportProps {
  projectId: string
  result: 'current' | 'outOfDate' | 'missing' | 'unknown' | 'checking' | 'calculating' | 'uncompared'
  onOpen: (reportId: string) => void
  onEdited?: () => void
  onReadEvidence?: () => void
  states?: ReportStates
  evidenceReportId?: string
}

function ModelSettings() {
  return <TextLink label={text.modelSettings} onClick={() => withReturnFrom(() => {
    useUIStore.getState().requestSettingsSection('assistant-model')
    useUIStore.getState().setSlidePanel('settings')
  })} />
}

function ReportJob({ record, progress, aborting, onAbort, onOpen, onRetry, states, titles }: {
  record: ReportJobRecord
  progress: number | null
  aborting: boolean
  onAbort?: () => void
  onOpen: (id: string) => void
  onRetry?: () => void
  states?: ReportStates
  titles?: Record<string, string>
}) {
  const { status, mode, error, version, report_id: reportId } = record
  const writing = mode === 'regenerate' ? text.rewriting : mode === 'mapping' ? text.mapping : text.writing
  const written = mode === 'regenerate' ? text.rewrittenDone : mode === 'mapping' ? text.mappedDone : text.writtenDone
  const stopped = status === 'aborted'
  const retry = onRetry && { label: text.retry, onClick: onRetry }
  const open = (status === 'done' || stopped) && version != null && mode !== 'mapping'
  return (
    <div className="grid gap-2">
      {status === 'running' && (
        <>
          <p role="status"><span>{writing}</span>{record.progress?.current && <> · <span>{sectionTitle(record.progress.current, titles)}</span></>}</p>
          {record.progress?.total > 0 && <p>{text.sectionsWritten(record.progress.done, record.progress.total)}</p>}
          <progress aria-label={text.progress} max={100} value={progress ?? undefined} />
          {onAbort && <Button label={text.stop} disabled={aborting ? text.stopping : undefined} onClick={onAbort} />}
        </>
      )}
      {status === 'failed' && (states ? (
        <states.Failed title={text.failed} cause={error || text.failureUnknown} others={retry ? [retry] : undefined} />
      ) : (
        <div role="alert"><p>{text.failed}</p><p>{error || text.failureUnknown}</p>{retry && <Button {...retry} />}</div>
      ))}
      {(status === 'done' || stopped) && <p role="status">{stopped ? text.stopped : written}</p>}
      {open && (
        <div>
          {stopped && <p>{text.partial}</p>}
          <Button label={text.open} onClick={() => onOpen(reportId)} />
        </div>
      )}
      {record.prose_failures.length > 0 && (
        <ul className="list-disc pl-5" aria-label={text.skipped}>
          {record.prose_failures.map((part, index) => (
            <li key={`${part.section_id}-${index}`}>{sectionTitle(part.section_id, titles)} · <span>{part.reason}</span></li>
          ))}
        </ul>
      )}
    </div>
  )
}

function NewReportForProject({ projectId, result, onOpen, onEdited, onReadEvidence, states, evidenceReportId }: NewReportProps) {
  const client = useQueryClient()
  const ids = useId()
  const writeReason = useUIStore(s => reportWriteReason(projectId, s))
  const openHere = useUIStore(s => isOpenReportProject(projectId, s))
  const viewer = useUIStore(s => s.readOnlyReason === 'viewer')
  const [open, setOpen] = useState(false)
  const [written, setWritten] = useState(false)
  const [title, setTitle] = useState('')
  const [language, setLanguage] = useState('en')
  const [style, setStyle] = useState('')
  const [readers, setReaders] = useState('')
  const [sections, setSections] = useState<string[]>([])
  const [starting, setStarting] = useState(false)
  const launch = useRef(false)
  const stopping = useRef(false)
  const [stopPending, setStopPending] = useState(false)
  const [refusal, setRefusal] = useState<{ message: string; model?: boolean } | null>(null)
  const [stopError, setStopError] = useState<string | null>(null)
  const [made, setMade] = useState<{ id: string; plainFallback?: boolean; modelProblem?: string } | null>(null)
  const reportedTerminal = useRef<string | null>(null)
  function noteTerminal(record: ReportJobRecord) {
    if (record.mode !== 'generate' || (record.status !== 'done' && record.status !== 'aborted')) return
    const key = `${record.report_id}:${record.started_at}`
    if (reportedTerminal.current === key) return
    reportedTerminal.current = key
    onEdited?.()
  }
  const job = useReportJob(openHere ? projectId : null, { onFinished: noteTerminal })
  // Observe the hook's query without starting a second poll.
  const status = useQuery({
    queryKey: REPORT_JOB_KEY(projectId), queryFn: () => getGenerateStatus(projectId),
    enabled: false, retry: false,
  })
  const health = useQuery({ queryKey: ['chat', 'health'], queryFn: getChatHealth, enabled: open && written, retry: false })
  const document = useQuery({
    queryKey: REPORT_DOC_KEY(projectId, evidenceReportId ?? '', null),
    queryFn: () => getReport(projectId, evidenceReportId!),
    enabled: !!evidenceReportId && ((open && written) || job.record != null), retry: false,
  })
  const availableSections = document.data?.sections.map(section => ({ id: section.section_id, title: section.heading }))
  const choices = availableSections?.length ? availableSections : DEFAULT_SECTION_CHOICES
  const titles = availableSections && Object.fromEntries(availableSections.map(section => [section.id, section.title]))
  const unusable = written ? (health.isPending ? text.modelCheck : health.data?.chat_ready === false || refusal?.model ? text.noModel : undefined) : undefined
  const statusError = status.error
  const interrupted = isReportError(statusError) && statusError.detail.error_kind === 'report_interrupted'
  const currentRecord = interrupted ? null : job.record
  const running = currentRecord?.status === 'running'
  const cannotStart = writeReason ?? (starting ? text.starting : running ? text.busy :
    status.isPending ? text.jobCheck : status.isError && !interrupted ? text.jobUnavailable :
    result === 'checking' ? text.checking : result === 'calculating' ? text.solving : result === 'missing' ? text.noResult :
    result === 'unknown' ? text.evidenceUnavailable : undefined)
  const formBlocked = cannotStart ?? unusable ?? (written && !language.trim() ? text.languageNeeded : undefined)

  // The display follows server state even if a stale form remains open during a project-role change.
  useEffect(() => { if (viewer) setOpen(false) }, [viewer])

  function openForm(retryWritten = false) {
    setRefusal(null)
    setWritten(retryWritten)
    if (!retryWritten) {
      setTitle('')
      setLanguage('en')
      setStyle('')
      setReaders('')
      setSections([])
    }
    setOpen(true)
  }

  async function start() {
    if (launch.current || formBlocked || reportWriteReason(projectId, useUIStore.getState())) return
    launch.current = true
    setStarting(true)
    setRefusal(null)
    setStopError(null)
    setMade(null)
    try {
      if (!written) {
        const created = await createEvidenceOnlyReport(projectId, title.trim())
        setMade({ id: created.report_id })
        void client.invalidateQueries({ queryKey: REPORTS_LIST_KEY(projectId) })
        void client.invalidateQueries({ queryKey: REPORT_EVIDENCE_HASH_KEY(projectId) })
        onEdited?.()
      } else {
        const options: GenerateReportOptions = { language: language.trim() }
        if (title.trim()) options.title = title.trim()
        const instruction = [style.trim() && text.styleInstruction(style.trim()), readers.trim() && text.readersInstruction(readers.trim())].filter(Boolean)
        if (instruction.length) options.instruction = instruction.join('\n')
        if (sections.length) options.sections = choices.map(section => section.id).filter(id => sections.includes(id))
        const response = await job.start(options)
        if (response.mode === 'plain') {
          setMade({ id: response.report_id, plainFallback: true, modelProblem: response.model_problem })
          onEdited?.()
        } else {
          // Keep the launch locked until the first status read after acceptance.
          // If the job finished before that read, the hook never saw it running.
          const first = await status.refetch({ cancelRefetch: false })
          if (first.data?.report_id === response.report_id && first.data.status !== 'running') {
            void client.invalidateQueries({ queryKey: REPORTS_LIST_KEY(projectId) })
            void client.invalidateQueries({ queryKey: REPORT_EVIDENCE_HASH_KEY(projectId) })
            noteTerminal(first.data)
          }
        }
      }
      setOpen(false)
    } catch (error) {
      const inFlight = isReportError(error, 'report_job_in_flight')
      setRefusal({
        message: inFlight ? text.refusedBusy :
          written ? reportJobErrorMessage(error, text.makeFailed) : reportErrorMessage(error, text.makeFailed),
        model: isNoLlmRefusal(error),
      })
      if (inFlight) await status.refetch({ cancelRefetch: false })
    } finally {
      launch.current = false
      setStarting(false)
    }
  }

  async function stop() {
    if (stopping.current || job.aborting || reportWriteReason(projectId, useUIStore.getState())) return
    stopping.current = true
    setStopPending(true)
    setStopError(null)
    try { await job.abort() }
    catch (error) { setStopError(reportJobErrorMessage(error, text.stopFailed)) }
    finally { stopping.current = false; setStopPending(false) }
  }

  if (viewer) return null
  const make = { label: refusal ? text.retry : text.submit, onClick: () => { void start() }, disabled: formBlocked }
  return (
    <div className="grid gap-3">
      {openHere && interrupted && (!made || job.isRunning) && (
        <div role="alert">
          <p>{statusError.detail.message}</p>
          <Button label={text.retry} disabled={cannotStart} onClick={() => openForm(true)} />
        </div>
      )}
      <div>
        <Button label={text.start} disabled={cannotStart} onClick={() => openForm()} />
        {openHere && status.isError && !interrupted && <Button label={text.retry} onClick={() => { void status.refetch() }} />}
        {result === 'unknown' && onReadEvidence && <Button label={text.retry} onClick={onReadEvidence} />}
      </div>
      {made && !running && (
        <div className="grid gap-2">
          <p role="status">{made.plainFallback ? text.fallback : text.made}</p>
          {made.plainFallback && <div>{made.modelProblem && <p>{made.modelProblem}</p>}<ModelSettings /></div>}
          <Button label={text.open} onClick={() => onOpen(made.id)} />
        </div>
      )}
      {currentRecord && (!made || running) && (
        <ReportJob record={currentRecord} progress={job.progressPct} aborting={job.aborting || stopPending} states={states} titles={titles}
          onAbort={!writeReason ? () => { void stop() } : undefined}
          onOpen={onOpen} onRetry={!cannotStart ? () => openForm(true) : undefined} />
      )}
      {stopError && <p className="text-failed" role="alert">{stopError}</p>}
      <Dialog title={text.choice} open={open} onClose={() => { if (!launch.current) setOpen(false) }} main={make}>
        <div className="grid gap-3">
          {(result === 'outOfDate' || result === 'uncompared') && (
            <Band kind="outOfDate" text={result === 'outOfDate' ? text.staleResult : text.uncomparedResult} />
          )}
          <ChoiceCards label={text.choice}>
            <ChoiceCard title={text.plain} text={text.plainDetail} selected={!written} onSelect={() => { setWritten(false); setRefusal(null) }} />
            <ChoiceCard title={text.written} text={text.writtenDetail} selected={written} onSelect={() => { setWritten(true); setRefusal(null) }} />
          </ChoiceCards>
          <Field id={`${ids}-title`} label={text.title} value={title} input={{ type: 'text' }} onChange={setTitle} />
          {written && (
            <>
              <Field id={`${ids}-language`} label={text.language} value={language} input={{ type: 'text' }} onChange={setLanguage} />
              <Field id={`${ids}-style`} label={text.style} value={style} input={{ type: 'text' }} onChange={setStyle} />
              <Field id={`${ids}-readers`} label={text.readers} value={readers} input={{ type: 'text' }} onChange={setReaders} />
              <fieldset className="grid gap-1">
                <legend>{text.sections}</legend>
                <p className="text-ui-small text-ink-600">{text.sectionsHelp}</p>
                {choices.map(section => (
                  <label className="flex items-center gap-2" key={section.id}>
                    <input type="checkbox" checked={sections.includes(section.id)} onChange={event => {
                      const checked = event.currentTarget.checked
                      setSections(selected => checked ? [...selected, section.id] : selected.filter(id => id !== section.id))
                    }} />
                    {section.title}
                  </label>
                ))}
              </fieldset>
            </>
          )}
          {written && (health.data?.chat_ready === false || refusal?.model) && <ModelSettings />}
          {refusal && <p className="text-failed" role="alert">{refusal.message}</p>}
        </div>
      </Dialog>
    </div>
  )
}

export function NewReport(props: NewReportProps) {
  return <NewReportForProject key={props.projectId} {...props} />
}
