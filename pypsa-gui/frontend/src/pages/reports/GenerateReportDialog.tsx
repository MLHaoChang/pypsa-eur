// The "Generate report…" dialog (WP7b, plan §WP7).
//
// Collects what `POST /{name}/reports/generate` takes — a title, the
// language (`en` by default, any free text the model can follow), an optional
// subset of sections, an optional instruction — and hands it to `onGenerate`
// (the panel's `useReportJob().start`). The backend's refusal kinds become
// the toast copy promised in the plan; the dialog stays open on a refusal so
// the user can change the input, and closes on success.
//
// Section choices: the panel passes the section ids + headings of the newest
// evidence-only document when one exists (that is the skeleton the generator
// writes into); otherwise the fixed catalogue below — the 12 Energy Hub
// sections in `REPORT_SECTIONS` order with their `SECTION_TITLES` from
// `services/reports/docx_writer.py`, preceded by the executive summary
// (`services/reports/assemble.py::EXECUTIVE_SUMMARY_ID`). Nothing checked
// means "all sections" (the backend's default set).
//
// WP11 — template: with a `project`, the dialog lists the Project's
// `report_template` uploads (plain `listUploads`, no query client needed
// here) after "Built-in default" and sends the choice as `template_file_id`.
// The template's detected language is known only once a report has been
// bound to it (`GET …/{id}/template`), so the caller passes what it knows
// as `templateLanguages` (file_id → language) and the dialog pre-fills the
// language field from it when a template is picked; the field stays
// editable, and switching back to the default keeps what is typed.
import { useEffect, useId, useState, type FormEvent } from 'react'
import { Sparkles, Trash2 } from 'lucide-react'
import toast from 'react-hot-toast'
import { roleWords } from '../commercial/designerModel'
import { AddLlmProfileLink, isNoLlmRefusal, toastReportRefusal } from './llmProfileLink'
import {
  getReportVariants, reportChartErrorMessage, reportJobErrorMessage,
  type GenerateReportOptions, type ReportVariant, type ReportVariantsInfo,
} from '../../api/reports'
import { listUploads, type UploadMeta } from '../../api/uploads'
import { Dialog } from '../../components/Dialog'
import { Btn } from '../../components/PageKit'
import { removeChart, useReportCharts } from '../results/reportCharts'

export interface SectionChoice { id: string; title: string }

/** Mirrors `docx_writer.SECTION_TITLES` in `REPORT_SECTIONS` order, plus the summary. */
export const DEFAULT_SECTION_CHOICES: readonly SectionChoice[] = [
  { id: 'executive_summary', title: 'Executive summary' },
  { id: 'target', title: 'Availability target and achieved adequacy' },
  { id: 'certification', title: 'Reliability check (sequential Monte Carlo)' },
  { id: 'cost', title: 'Cost at target' },
  { id: 'frontier', title: 'Cost-vs-availability frontier' },
  { id: 'sizing', title: 'Sizing of the least-cost plan' },
  { id: 'redundancy', title: 'Redundancy options' },
  { id: 'levers', title: 'Optimisation levers' },
  { id: 'dtc', title: 'Critical-load (DtC) stress' },
  { id: 'fmea_top', title: 'Residual failure modes (FMEA top-N)' },
  { id: 'tea', title: 'Techno-economic summary (LCOE / LCOH)' },
  { id: 'gates', title: 'Dynamics gates' },
  { id: 'multi_energy', title: 'Multi-energy adequacy' },
]

const INPUT = 'w-full px-2 py-1 text-[12px] border border-border rounded bg-bg text-text'

function formatTemplateOption(t: UploadMeta): string {
  const d = new Date(t.uploaded_at * 1000)
  return Number.isNaN(d.getTime()) ? t.filename : `${t.filename} · ${d.toLocaleDateString()}`
}

export function GenerateReportDialog({
  open, onClose, onGenerate, sectionChoices, defaultTitle, project, templateLanguages,
}: {
  open: boolean
  onClose: () => void
  /** `useReportJob().start` — resolves once the job is accepted. */
  onGenerate: (opts: GenerateReportOptions) => Promise<unknown>
  sectionChoices?: readonly SectionChoice[] | null
  defaultTitle?: string
  /** WP11: the Project whose `report_template` uploads the template select lists. */
  project?: string | null
  /** WP11: template `file_id` → detected language, when the caller knows it. */
  templateLanguages?: Record<string, string> | null
}) {
  const ids = useId()
  const [title, setTitle] = useState(defaultTitle ?? '')
  const [language, setLanguage] = useState('en')
  const [picked, setPicked] = useState<string[]>([])
  const [instruction, setInstruction] = useState('')
  const [templateId, setTemplateId] = useState('')
  const [templates, setTemplates] = useState<UploadMeta[]>([])
  const [variant, setVariant] = useState<ReportVariant | ''>('')
  const [variants, setVariants] = useState<ReportVariantsInfo | null>(null)
  const [participant, setParticipant] = useState('')
  const [pending, setPending] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [errorSource, setErrorSource] = useState<unknown>(null)
  const saved = useReportCharts(project ?? null, open)

  // Reset the form on every open so a second report starts clean.
  useEffect(() => {
    if (!open) return
    setTitle(defaultTitle ?? '')
    setLanguage('en')
    setPicked([])
    setInstruction('')
    setTemplateId('')
    setVariant('')
    setError(null); setErrorSource(null)
    setPending(false)
  }, [open, defaultTitle])

  // The Project's templates, read on every open; a failed read leaves the
  // built-in default as the only choice (the dialog still generates).
  useEffect(() => {
    if (!open || !project) { setTemplates([]); return }
    let cancelled = false
    listUploads(project, 'report_template')
      .then(list => { if (!cancelled) setTemplates(list) })
      .catch(() => { if (!cancelled) setTemplates([]) })
    return () => { cancelled = true }
  }, [open, project])

  // Business-case 19: the variants the project's compared options allow. A failed read
  // leaves Standard as the only choice, as the template list does.
  useEffect(() => {
    if (!open || !project) { setVariants(null); return }
    let cancelled = false
    getReportVariants(project)
      .then(v => { if (!cancelled) setVariants(v) })
      .catch(() => { if (!cancelled) setVariants(null) })
    return () => { cancelled = true }
  }, [open, project])

  const variantChoices: { id: ReportVariant; label: string; rule: string }[] = []
  if (variants && !variants.stale) {
    if (variants.rankable_npv >= 2) {
      variantChoices.push({
        id: 'top_npv', label: 'Top 3 by NPV',
        rule: variants.rankable_npv <= 3
          ? `Ranks the options by NPV, highest first. Shows all ${variants.rankable_npv} options.`
          : 'Ranks the options by NPV, highest first. The report shows the top 3.',
      })
    }
    if (variants.rankable_irr >= 2) {
      variantChoices.push({
        id: 'greatest_irr', label: 'Greatest IRR',
        rule: 'Ranks the options by IRR, highest first. The report shows the option with the greatest IRR.',
      })
    }
  }
  // 19b: the parties of the stored investment case; the compare being stale does not hide them.
  const parties = variants?.participants ?? []
  if (parties.length > 0) {
    variantChoices.push({
      id: 'per_participant', label: 'One report per participant',
      rule: "Reports one participant's NPV and yearly cash. Choose who.",
    })
  }
  const showVariants = variantChoices.length > 0 || (variants?.stale ?? false)

  function pickVariant(id: ReportVariant | '') {
    setVariant(id)
    // No empty pick: a participant report always has a participant.
    if (id === 'per_participant' && !parties.some(p => p.id === participant)) {
      setParticipant(parties[0]?.id ?? '')
    }
  }

  function pickTemplate(id: string) {
    setTemplateId(id)
    const known = id ? templateLanguages?.[id] : undefined
    if (known) setLanguage(known)
  }

  const choices = sectionChoices && sectionChoices.length > 0 ? sectionChoices : DEFAULT_SECTION_CHOICES

  const toggle = (id: string) =>
    setPicked(p => (p.includes(id) ? p.filter(x => x !== id) : [...p, id]))

  async function submit(e: FormEvent) {
    e.preventDefault()
    if (pending) return
    const lang = language.trim()
    if (!lang) {
      setError('A language is required (for example "en").')
      return
    }
    const opts: GenerateReportOptions = { language: lang }
    if (title.trim()) opts.title = title.trim()
    // Keep the document's order, not the click order.
    const ordered = choices.map(c => c.id).filter(id => picked.includes(id))
    if (ordered.length > 0) opts.sections = ordered
    if (instruction.trim()) opts.instruction = instruction.trim()
    if (variant) opts.variant = variant
    if (variant === 'per_participant' && participant) opts.participant = participant
    if (templateId) opts.template_file_id = templateId
    setPending(true)
    setError(null); setErrorSource(null)
    try {
      const out = await onGenerate(opts)
      const plain = out as { mode?: string; model_problem?: string } | null
      if (plain?.mode === 'plain') {
        toast.success(plain.model_problem
          ? 'Plain report built from the stored results, without a written summary.'
          : 'Plain report built from the stored results: no LLM key needed.')
      } else {
        toast.success('Report generation started')
      }
      onClose()
    } catch (err) {
      const msg = reportJobErrorMessage(err, 'Could not start the report')
      setError(msg)
      setErrorSource(err)
      toastReportRefusal('Could not start the report', msg, err)
    } finally {
      setPending(false)
    }
  }

  return (
    <Dialog
      open={open}
      onClose={() => { if (!pending) onClose() }}
      title="Generate report"
      dismissOnBackdrop={!pending}
      panelClassName="bg-bg rounded-xl shadow-2xl w-[520px] max-w-[95vw] overflow-hidden"
    >
      <form onSubmit={submit} className="p-4 flex flex-col gap-3" data-testid="generate-report-form">
        <h2 className="text-sm font-semibold text-text inline-flex items-center gap-2">
          <Sparkles size={14} aria-hidden="true" /> Generate report
        </h2>
        <p className="text-[11.5px] text-muted">
          The active LLM profile writes prose for each section from the evidence the
          session's studies produced. Tables and figures stay computed; every number in
          the prose is checked against the evidence and flagged when it is not found.
        </p>

        <div className="flex flex-col gap-1">
          <label htmlFor={`${ids}-title`} className="text-[10.5px] font-medium text-muted">Title</label>
          <input
            id={`${ids}-title`}
            className={INPUT}
            value={title}
            onChange={e => setTitle(e.target.value)}
            placeholder="Study report — <project> (default)"
            disabled={pending}
          />
        </div>

        {project && (
          <div className="flex flex-col gap-1">
            <label htmlFor={`${ids}-template`} className="text-[10.5px] font-medium text-muted">Template</label>
            <select
              id={`${ids}-template`}
              className={INPUT}
              value={templateId}
              onChange={e => pickTemplate(e.target.value)}
              disabled={pending}
              title="The Word file the report renders into; upload templates from an open report's viewer"
            >
              <option value="">Built-in default</option>
              {templates.map(t => (
                <option key={t.file_id} value={t.file_id}>{formatTemplateOption(t)}</option>
              ))}
            </select>
          </div>
        )}

        <div className="flex flex-col gap-1">
          <label htmlFor={`${ids}-language`} className="text-[10.5px] font-medium text-muted">Language</label>
          <input
            id={`${ids}-language`}
            className={INPUT}
            value={language}
            onChange={e => setLanguage(e.target.value)}
            placeholder="en"
            disabled={pending}
            list={`${ids}-languages`}
          />
          <datalist id={`${ids}-languages`}>
            <option value="en" />
            <option value="de" />
            <option value="fr" />
            <option value="es" />
            <option value="nl" />
          </datalist>
        </div>

        {showVariants && (
          <fieldset className="flex flex-col gap-1 min-w-0" disabled={pending} data-testid="report-variants">
            <legend className="text-[10.5px] font-medium text-muted">Report variant</legend>
            {variants?.stale && (
              <p className="text-[11px] text-muted" role="status">
                Out of date: the inputs changed after the last option compare. Run the compare again to rank the options. Until then only the standard report{parties.length > 0 ? ' and the participant report are' : ' is'} offered.
              </p>
            )}
            {variantChoices.length > 0 && (
              <>
                {[{ id: '' as const, label: 'Standard', rule: '' }, ...variantChoices].map(v => (
                  <label key={v.id || 'standard'} className="inline-flex items-center gap-1.5 text-[11.5px] text-text cursor-pointer">
                    <input type="radio" name={`${ids}-variant`} checked={variant === v.id}
                           onChange={() => pickVariant(v.id)} />
                    {v.label}
                  </label>
                ))}
                {variant && (
                  <p className="text-[10.5px] text-muted" data-testid="report-variant-rule">
                    {variantChoices.find(v => v.id === variant)?.rule}
                  </p>
                )}
                {variant === 'per_participant' && (
                  <select aria-label="Participant" data-testid="report-participant"
                          className={INPUT}
                          value={participant} onChange={e => setParticipant(e.target.value)}>
                    {parties.map(p => (
                      <option key={p.id} value={p.id}>{p.name} · {roleWords(p.role)}</option>
                    ))}
                  </select>
                )}
              </>
            )}
          </fieldset>
        )}

        <fieldset className="flex flex-col gap-1 min-w-0" disabled={pending}>
          <legend className="text-[10.5px] font-medium text-muted">
            Sections <span className="font-normal">(none checked = all)</span>
          </legend>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-x-3 gap-y-0.5 max-h-[180px] overflow-y-auto pr-1">
            {choices.map(c => (
              <label key={c.id} className="inline-flex items-start gap-1.5 text-[11.5px] text-text cursor-pointer">
                <input
                  type="checkbox"
                  value={c.id}
                  checked={picked.includes(c.id)}
                  onChange={() => toggle(c.id)}
                  className="mt-0.5"
                />
                <span className="truncate" title={c.title}>{c.title}</span>
              </label>
            ))}
          </div>
        </fieldset>

        <div className="flex flex-col gap-1">
          <label htmlFor={`${ids}-instruction`} className="text-[10.5px] font-medium text-muted">Instruction</label>
          <input
            id={`${ids}-instruction`}
            className={INPUT}
            value={instruction}
            onChange={e => setInstruction(e.target.value)}
            placeholder="Optional — e.g. address the board, keep each section under 150 words"
            disabled={pending}
          />
        </div>

        {project && (
          <section className="flex flex-col gap-1" aria-labelledby={`${ids}-charts`} data-testid="report-charts-list">
            <h3 id={`${ids}-charts`} className="text-[10.5px] font-medium text-muted">Charts added from results</h3>
            {!saved.loaded ? null : saved.charts.length === 0 ? (
              <p className="text-[11.5px] text-muted">
                No charts added yet. Use "Add to report" on a chart in Results.
              </p>
            ) : (
              <ul className="flex flex-col gap-1 max-h-[200px] overflow-y-auto pr-1">
                {saved.charts.map(c => (
                  <li key={c.id} className="flex items-start justify-between gap-2 text-[11.5px]">
                    <span className="min-w-0">
                      <span className="block text-text [overflow-wrap:anywhere]">{c.title}</span>
                      <span className="block text-[10.5px] text-muted font-mono [overflow-wrap:anywhere]">{c.source_line}</span>
                      {(c.out_of_date_when_added || c.earlier_solve) && (
                        <span className="block text-[10.5px] text-muted">
                          {[c.out_of_date_when_added && 'Out of date when added', c.earlier_solve && 'From an earlier solve']
                            .filter(Boolean).join(' · ')}
                        </span>
                      )}
                    </span>
                    <button
                      type="button"
                      className="shrink-0 inline-flex items-center gap-1 text-muted hover:text-danger"
                      aria-label={`Remove ${c.title} from report`}
                      onClick={async () => {
                        try {
                          await removeChart(project, c.id)
                          toast.success('Removed from report')
                        } catch (err) {
                          toast.error(reportChartErrorMessage(err, saved.limit))
                        }
                      }}
                    >
                      <Trash2 size={11} aria-hidden="true" /> Remove
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </section>
        )}

        {error && (
          <p className="text-[11.5px] text-danger" data-testid="generate-error" role="alert">{error}{isNoLlmRefusal(errorSource) && <> <AddLlmProfileLink /></>}</p>
        )}

        <div className="flex justify-end gap-2 mt-1">
          <Btn type="button" onClick={onClose} disabled={pending}>Cancel</Btn>
          <Btn type="submit" variant="primary" disabled={pending} data-testid="generate-submit">
            <Sparkles size={12} /> {pending ? 'Starting…' : 'Generate'}
          </Btn>
        </div>
      </form>
    </Dialog>
  )
}
