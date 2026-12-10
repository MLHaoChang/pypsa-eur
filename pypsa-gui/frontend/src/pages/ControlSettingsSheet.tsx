// The control-settings sheet of the picked intent-comparison row (DC 10a, slice 2): the pick action in the
// comparison table, and the download beside the PSS/E cases. Thin: the pick, its state against the latest campus
// run and the row-status counts are the backend's. An unknown state is never shown as fresh.
import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  campusApi, errorText, SHEET_ROW_STATUSES, type ControlSettingsSheet, type SheetFile,
} from '../api/campusElectrical'
import { DESIGN_INTENTS, intentComparisonApi, type DesignIntent, type IntentRow } from '../api/intentComparison'
import { bundleErrorMessage } from '../api/projects'
import { Btn, Tag } from '../components/PageKit'
import { downloadBlob } from './results/shared'

/** "B. Keep diesel + MV smoothing BESS": the comparison's own words for an intent. */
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
        ? <Tag tone="accent">Control settings picked</Tag>
        : jobId && (
          <Btn onClick={() => onPick(row.intent)} disabled={busy} data-testid={`intent-pick-btn-${row.intent}`}
            title="Keep this row's control-settings sheet; download it with the PSS/E case in Results">
            Use this row's control settings
          </Btn>)}
    </div>
  )
}

/** The line under the comparison table after a pick, or why it was refused. */
export function PickLine({ sheet, error, jobId }: {
  sheet: ControlSettingsSheet | undefined; error: unknown; jobId: string | undefined
}) {
  if (error) {
    return <p className="text-[11px] text-err" role="alert" data-testid="intent-pick-error">{errorText(error)}</p>
  }
  if (!sheet?.chosen) return null
  return (
    <p className="text-[11px] text-muted" data-testid="intent-pick-line">
      Control settings picked: {intentWords(sheet.intent)}
      {sheet.job_id !== jobId && ', from an earlier comparison'}. Download the sheet with the PSS/E case in Results.
    </p>
  )
}

const STATE_COPY = 'are out of date: the network or the grid code changed since the comparison. Run the comparison again and pick a row.'

/** The sheet beside the PSS/E cases: the picked intent, whether it passed, its state against the latest run,
 *  its row-status counts and the two downloads. */
export function ControlSettingsBlock({ name, sheet }: { name: string; sheet: ControlSettingsSheet | undefined }) {
  const qc = useQueryClient()
  const [busy, setBusy] = useState<SheetFile | null>(null)
  const [failure, setFailure] = useState<string | null>(null)
  async function download(file: SheetFile) {
    setBusy(file)
    setFailure(null)
    try {
      const { blob, state } = await campusApi.controlSettingsFile(name, file)
      downloadBlob(file, blob)
      // The run moved since the listing was read: show its state now, beside the file just saved.
      if (state !== sheet?.state) qc.invalidateQueries({ queryKey: ['campus-psse', name] })
    } catch (e) {
      setFailure(`${file} could not be downloaded. ${await bundleErrorMessage(e)}`)
    } finally {
      setBusy(null)
    }
  }
  let body
  if (!sheet) body = null
  else if (sheet.error) {
    body = <p className="text-[12px] text-warn" data-testid="sheet-unreadable">{sheet.error}</p>
  } else if (!sheet.chosen) {
    body = (
      <p className="text-[12px] text-muted" data-testid="sheet-none">
        No control-settings sheet is picked. Pick a converged row in the Intent comparison of the Grid study.
      </p>)
  } else {
    const passed = sheet.outcome === 'pass'
    const flags = sheet.sheet_flag_count ?? 0
    body = (
      <>
        {sheet.state === 'stale' && (
          <p data-testid="sheet-stale" role="status" className="text-[12px] text-warn border border-warn/40 rounded px-3 py-2 mb-2">
            control_settings.csv and control_settings.json {STATE_COPY}
          </p>)}
        <div className="flex flex-wrap items-center gap-2 text-[12px]">
          <span>{intentWords(sheet.intent)}</span>
          {!passed && <Tag tone="warn">Picked row did not pass its checks</Tag>}
          {flags > 0 && <Tag tone="warn">{flags} {flags === 1 ? 'setting' : 'settings'} flagged</Tag>}
          {sheet.state === 'unknown' && (
            <span className="text-muted" data-testid="sheet-unknown">Not checked against this run</span>)}
          {sheet.files.map(f => (
            <Btn key={f.name} onClick={() => download(f.name)} disabled={busy === f.name}
              aria-label={`Download ${f.name}`} data-testid={`sheet-download-${f.name}`}>
              Download {f.name.endsWith('.csv') ? 'CSV' : 'JSON'}
            </Btn>))}
        </div>
        <p className="text-[11px] text-muted tabular-nums" data-testid="sheet-counts">
          {SHEET_ROW_STATUSES.map(s => `${sheet.status_counts[s] ?? 0} ${s}`).join(' · ')}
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
