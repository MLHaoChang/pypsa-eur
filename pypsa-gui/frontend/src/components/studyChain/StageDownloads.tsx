// A study-chain card's Downloads row (DC 37 PR3a): the existing downloads of the stage, each the same
// shared component its other home renders (components/downloads), so labels, guards and error words
// are one. No new endpoints. A stage with nothing to download shows no row at all. "Out of date" is
// the stage record's flag, in words beside the buttons; the download itself stays available. The request list is
// built from the current assumptions when clicked, so it never carries the mark.
import type { ReactNode } from 'react'
import { useState } from 'react'
import { DataRequestDownload, openRequestCount } from '../downloads/DataRequestDownload'
import { FmecaDownload, useFmeca } from '../downloads/FmecaDownload'
import { ResultsWorkbookDownload } from '../downloads/ResultsWorkbookDownload'
import { useWorkbookBlocked, useWorkbookViews } from '../../layout/sidebar/ResultsWorkbookPicker'
import DownloadReport from '../../pages/hubDesign/DownloadReport'
import type { AssumptionRow, StageRow } from '../../api/studyChain'

function DownloadsRow({ row, testId, marks = true, children }: { row: StageRow, testId: string, marks?: boolean, children: ReactNode }) {
  return (
    <div data-testid={testId} className="flex flex-col gap-1 pl-6">
      <p className="text-[11px] text-muted">Downloads</p>
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
        {children}
        {marks && row.status === 'out_of_date' && (
          <span data-testid={`${testId}-out-of-date`} className="text-[11px] text-warn">Out of date</span>
        )}
      </div>
    </div>
  )
}

const hasRecord = (row: StageRow) => row.status === 'done' || row.status === 'out_of_date'

function InputsDownloads({ row, project, rows }: { row: StageRow, project: string, rows: AssumptionRow[] | undefined }) {
  const [error, setError] = useState<string | null>(null)
  const openCount = openRequestCount(rows)
  if (openCount === 0) return null
  return (
    <DownloadsRow row={row} testId="stage-inputs-downloads" marks={false}>
      <DataRequestDownload project={project} openCount={openCount} testId="stage-inputs-request-download"
        onStart={() => setError(null)} onError={setError} />
      {error && <span role="alert" className="text-[11px] text-danger">{error}</span>}
    </DownloadsRow>
  )
}

function RamDownloads({ row }: { row: StageRow }) {
  const fmeca = useFmeca(hasRecord(row))
  const count = fmeca.data?.rows?.length ?? 0
  if (count === 0) return null
  return (
    <DownloadsRow row={row} testId="stage-ram-downloads">
      <FmecaDownload rowCount={count} loading={fmeca.isLoading} />
    </DownloadsRow>
  )
}

function DispatchDownloads({ row }: { row: StageRow }) {
  const views = useWorkbookViews(hasRecord(row))
  const blocked = useWorkbookBlocked(hasRecord(row)).data ?? null
  // Nothing to download when the listing holds no tab and no kept run is out of date.
  if (!views.data || (!blocked && !views.data.some(v => v.available))) return null
  return <DownloadsRow row={row} testId="stage-dispatch-downloads" marks={false}><ResultsWorkbookDownload outOfDate={row.status === 'out_of_date'} /></DownloadsRow>
}

export default function StageDownloads({ row, project, assumptionRows }: {
  row: StageRow, project: string | null, assumptionRows: AssumptionRow[] | undefined,
}) {
  if (!project) return null
  if (row.stage === 'inputs') return <InputsDownloads row={row} project={project} rows={assumptionRows} />
  if (row.stage === 'ram' && hasRecord(row)) return <RamDownloads row={row} />
  if (row.stage === 'dispatch' && hasRecord(row)) return <DispatchDownloads row={row} />
  if (row.stage === 'report' && hasRecord(row)) {
    return <DownloadsRow row={row} testId="stage-report-downloads"><DownloadReport project={project} /></DownloadsRow>
  }
  return null
}
