// The control-settings sheet of the picked intent-comparison row (DC 10a, slice 2): the pick action in the
// comparison table, and the download beside the PSS/E cases. Thin: the pick, its state against the latest campus
// run and the row-status counts are the backend's. An unknown state is never shown as fresh.
import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  campusApi, errorText, SHEET_ROW_STATUSES, type ControlSettingsSheet,
} from '../api/campusElectrical'
import { DESIGN_INTENTS, intentComparisonApi, type DesignIntent, type IntentRow } from '../api/intentComparison'
import { SheetFileButton } from '../components/downloads/CampusCaseDownloads'
import { Btn, Tag } from '../components/PageKit'
import { openFlowTarget, openFlowTargetInPlace, showResultsTab, withReturnFrom } from '../layout/flowNavigation'
import { useUIStore } from '../store/uiStore'

/** The `data-panel-section` ids the two links scroll to (request-then-scroll, `usePanelSectionScroll`). */
export const SHEET_SECTION = 'control-settings-sheet'
export const INTENT_SECTION = 'intent-comparison'

/** Show the sheet beside the PSS/E case: the campus results (a Results tab in Expert), scrolled to the sheet;
 *  Back names Intent comparison. */
export function showControlSettingsSheet(): void {
  const ui = useUIStore.getState()
  ui.requestPanelSection('campusResults', SHEET_SECTION)
  if (ui.uiMode === 'guided') {
    openFlowTargetInPlace({ section: 'results', panel: 'campusResults', component: null, entity: null, field: null })
  } else showResultsTab('grid_code', { from: 'Intent comparison' })
}

/** Show Intent comparison in the Grid study, scrolled to it; Back returns to the sheet. */
export function showIntentComparison(): void {
  const ui = useUIStore.getState()
  ui.requestPanelSection('campusStudy', INTENT_SECTION)
  const target = { section: 'scenarios', panel: 'campusStudy', component: null, entity: null, field: null } as const
  if (ui.uiMode === 'guided') openFlowTargetInPlace(target)
  else withReturnFrom(() => openFlowTarget(target), 'Control-settings sheet')
}

/** The sheet's row statuses in the words the app uses for them. */
const STATUS_WORDS: Record<string, string> = {
  set: 'set', ok: 'pass', flagged: 'flagged', 'not checked': 'not checked', 'needs EMT': 'need an EMT study',
}
/** "1 needs an EMT study", "5 need an EMT study": the one count whose word is a verb. */
function countWords(n: number, status: string): string {
  const w = STATUS_WORDS[status] ?? status
  return `${n} ${n === 1 && w.startsWith('need ') ? `needs ${w.slice(5)}` : w}`
}

/** A refused pick in the comparison's words: a 409 (the run is no longer held or not done) is out of date. */
export function pickRefusal(error: unknown): string {
  if ((error as { response?: { status?: number } } | null)?.response?.status === 409) {
    return 'Intent comparison: out of date. Run the comparison again.'
  }
  return `Intent comparison: ${errorText(error)}`
}

const LINK = 'text-link underline underline-offset-2'

/** "B. Keep the gensets + MV smoothing BESS": the comparison's own words for an intent. */
function intentWords(intent: string | null): string {
  const label = DESIGN_INTENTS.find(d => d.id === intent)?.label
  return label ? `${intent}. ${label}` : String(intent ?? '')
}

export const CONTROL_SETTINGS_KEY = (name: string) => ['campus-control-settings', name] as const

export function useControlSettings(name: string) {
  return useQuery({ queryKey: CONTROL_SETTINGS_KEY(name), queryFn: () => campusApi.controlSettings(name), retry: false })
}

/** Keeps a converged row's sheet; refreshes the pick everywhere it shows. */
export function useChooseRow(name: string) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({ jobId, intent }: { jobId: string; intent: DesignIntent }) =>
      intentComparisonApi.choose(name, jobId, intent),
    onSettled: () => {
      qc.invalidateQueries({ queryKey: CONTROL_SETTINGS_KEY(name) })
      qc.invalidateQueries({ queryKey: ['campus-psse', name] })
    },
  })
}

/** The pick cell of one comparison row: "Control settings picked" for the picked row of this run, else the
 *  action on a converged row; nothing on a row with no sheet. Flags of the row's sheet show either way. */
export function PickCell({ row, jobId, sheet, busy, onPick }: {
  row: IntentRow
  jobId: string | undefined
  sheet: ControlSettingsSheet | undefined
  busy: boolean
  onPick: (intent: DesignIntent) => void
}) {
  if (row.sheet_ok == null) return null
  const picked = sheet?.chosen && sheet.job_id === jobId && sheet.intent === row.intent
  const flags = row.sheet_flags?.length ?? 0
  return (
    <div className="mt-0.5" data-testid={`intent-pick-${row.intent}`}>
      {flags > 0 && (
        <div className="text-warn" data-testid={`intent-sheet-flags-${row.intent}`}>
          Control settings: {flags} {flags === 1 ? 'setting' : 'settings'} flagged
          <ul className="list-disc pl-4">{row.sheet_flags?.map((f, i) => <li key={i}>{f}</li>)}</ul>
        </div>)}
      {picked
        ? <Tag tone="neutral">Picked</Tag>
        : jobId && (
          <Btn onClick={() => onPick(row.intent)} disabled={busy} data-testid={`intent-pick-btn-${row.intent}`}
            title="Keep this row's control-settings sheet; download it with the PSS/E case in Results">
            Pick these control settings
          </Btn>)}
    </div>
  )
}

/** The line under the comparison table after a pick. A refused pick is the section's RefusalLine (`pickRefusal`). */
export function PickLine({ sheet, jobId }: { sheet: ControlSettingsSheet | undefined; jobId: string | undefined }) {
  if (!sheet?.chosen) return null
  return (
    <p className="text-[11px] text-muted" data-testid="intent-pick-line">
      Picked: {intentWords(sheet.intent)}{sheet.job_id !== jobId && ', from an earlier comparison'}.{' '}
      <button type="button" className={LINK} data-testid="intent-pick-sheet-link" onClick={showControlSettingsSheet}>
        Download the sheet with the PSS/E case ›
      </button>
    </p>
  )
}

/** What cannot be checked of an older pick, by `state_reason`. */
const CANT_TELL: Record<string, string | undefined> = {
  transformer_cost: 'the compared costs include the transformer',
  load_power_factor: 'the comparison counted the reactive power of all loads and links',
}

/** The sheet beside the PSS/E cases: the picked intent, whether it passed, its state against the latest run,
 *  its row-status counts and the two downloads. */
export function ControlSettingsBlock({ name, sheet }: { name: string; sheet: ControlSettingsSheet | undefined }) {
  const [failure, setFailure] = useState<string | null>(null)
  let body
  if (!sheet) body = null
  else if (sheet.error) {
    body = <p className="text-[12px] text-warn" data-testid="sheet-unreadable">{sheet.error}</p>
  } else if (!sheet.chosen) {
    body = (
      <p className="text-[12px] text-muted" data-testid="sheet-none">
        No control-settings sheet picked yet.{' '}
        <button type="button" className={LINK} data-testid="sheet-pick-link" onClick={showIntentComparison}>
          Pick a row in Intent comparison ›
        </button>
      </p>)
  } else {
    const passed = sheet.outcome === 'pass'
    const flags = sheet.sheet_flag_count ?? 0
    const unchecked = sheet.state === 'unknown' ? CANT_TELL[sheet.state_reason ?? ''] : undefined
    body = (
      <>
        {sheet.state === 'stale' && (
          <p data-testid="sheet-stale" role="status" className="text-[12px] text-warn border border-warn/40 rounded px-3 py-2 mb-2">
            The control-settings sheet is out of date: {sheet.state_reason === 'transformer_cost'
              ? 'an app update corrected how the comparison sizes the transformer and counts its cost.'
              : sheet.state_reason === 'load_power_factor'
              ? 'an app update corrected the reactive power of loads and links without a reactive demand, so the converters and the STATCOM can be too small.'
              : 'the network or grid code changed since the comparison.'}{' '}
            <button type="button" className={LINK} data-testid="sheet-rerun-link" onClick={showIntentComparison}>
              Run the comparison again ›
            </button>{' '}and pick a row.
          </p>)}
        {unchecked && (
          <p data-testid="sheet-unknown" role="status" className="text-[12px] text-muted mb-2">
            Can't tell whether {unchecked}.{' '}
            <button type="button" className={LINK} data-testid="sheet-rerun-link" onClick={showIntentComparison}>
              Run the comparison again ›
            </button>{' '}and pick a row.
          </p>)}
        <div className="flex flex-wrap items-center gap-2 text-[12px]">
          <span>{intentWords(sheet.intent)}</span>
          {!passed && <Tag tone="warn">Picked row did not pass its checks</Tag>}
          {flags > 0 && <Tag tone="warn">{flags} {flags === 1 ? 'setting' : 'settings'} flagged</Tag>}
          {sheet.state === 'unknown' && !unchecked && (
            <span className="text-muted" data-testid="sheet-unknown">Not checked against this run</span>)}
          {sheet.files.map(f => (
            <SheetFileButton key={f.name} project={name} file={f.name} sheetState={sheet.state}
              onStart={() => setFailure(null)} onFailure={setFailure} />))}
        </div>
        <p className="text-[11px] text-muted tabular-nums" data-testid="sheet-counts">
          {SHEET_ROW_STATUSES.map(s => countWords(sheet.status_counts[s] ?? 0, s)).join(' · ')}
        </p>
      </>)
  }
  return (
    <div className="mt-3" data-testid="sheet-block">
      <p className="text-[12px] font-medium">Control-settings sheet</p>
      {body}
      {failure && <p data-testid="sheet-download-error" role="status" className="text-[12px] text-warn mt-1">{failure}</p>}
    </div>
  )
}
