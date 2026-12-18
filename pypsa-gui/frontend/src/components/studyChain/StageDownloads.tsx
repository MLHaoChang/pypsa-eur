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
import { useQuery } from '@tanstack/react-query'
import { CaseDownloadButton, SheetFileButton } from '../downloads/CampusCaseDownloads'
import { campusApi, type PsseBundle } from '../../api/campusElectrical'
import { powerFactoryWhen } from '../../pages/CampusElectricalPanel'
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

const FOLD_AFTER = 3

/** One group of case files (a tool's cases, or the control-settings sheet) with its own out-of-date mark. */
function FileGroup({ title, testId, outOfDate, children }: { title: string, testId: string, outOfDate: boolean, children: ReactNode }) {
  return (
    <div data-testid={testId} className="flex flex-col gap-1">
      <p className="text-[11px] text-muted">{title}</p>
      {children}
      {outOfDate && <span data-testid={`${testId}-out-of-date`} className="text-[11px] text-warn">Out of date</span>}
    </div>
  )
}

function CaseList({ tool, project, bundles, when, onFailure }: {
  tool: 'psse' | 'powerfactory', project: string, bundles: PsseBundle[], when: (b: PsseBundle) => string, onFailure: (m: string) => void,
}) {
  const [all, setAll] = useState(false)
  const shown = all ? bundles : bundles.slice(0, FOLD_AFTER)
  return (
    <>
      {shown.map(b => (
        <div key={b.name} className="flex flex-wrap items-center gap-2 text-[11px]">
          <span className="tabular-nums">{when(b)}</span>
          <CaseDownloadButton tool={tool} project={project} bundle={b.name} when={when(b).toLowerCase()} onFailure={onFailure} />
        </div>
      ))}
      {bundles.length > FOLD_AFTER && (
        <button type="button" onClick={() => setAll(v => !v)} className="self-start text-[11px] text-link underline underline-offset-2">
          {all ? 'Show fewer' : `(${bundles.length - FOLD_AFTER} more) Show all`}
        </button>
      )}
    </>
  )
}

const hourWords = (b: PsseBundle) => b.period != null && b.hour != null ? `Period ${b.period}, hour ${b.hour}` : b.name

/** Dynamics: the PSS/E and PowerFactory cases and the control-settings sheet, from the same listings the Grid
 *  study results sections read. A group appears only when its files exist, so a run may show some of them. */
function DynamicsDownloads({ row, project }: { row: StageRow, project: string }) {
  const [failure, setFailure] = useState<string | null>(null)
  const on = hasRecord(row)
  const psse = useQuery({ queryKey: ['campus-psse', project], queryFn: () => campusApi.psse(project), retry: false, enabled: on })
  const pf = useQuery({ queryKey: ['campus-powerfactory', project], queryFn: () => campusApi.powerfactory(project), retry: false, enabled: on })
  const p = psse.data
  const f = pf.data
  const psseBundles = p && p.has_run && !p.error ? p.bundles : []
  const pfBundles = f && f.has_run && f.has_powerfactory && !f.error ? f.bundles : []
  const sheet = p?.control_settings
  const sheetFiles = sheet && sheet.chosen && !sheet.error ? sheet.files : []
  if (psseBundles.length + pfBundles.length + sheetFiles.length === 0) return null
  const stageOld = row.status === 'out_of_date'
  return (
    <DownloadsRow row={row} testId="stage-dynamics-downloads" marks={false}>
      <div className="flex w-full flex-col gap-2">
        {psseBundles.length > 0 && (
          <FileGroup title="PSS/E cases" testId="stage-dynamics-psse" outOfDate={stageOld || p!.stale}>
            <CaseList tool="psse" project={project} bundles={psseBundles} when={hourWords} onFailure={setFailure} />
          </FileGroup>
        )}
        {pfBundles.length > 0 && (
          <FileGroup title="PowerFactory cases" testId="stage-dynamics-powerfactory" outOfDate={stageOld || f!.stale}>
            <CaseList tool="powerfactory" project={project} bundles={pfBundles} onFailure={setFailure}
              when={b => powerFactoryWhen(b as never)} />
          </FileGroup>
        )}
        {sheetFiles.length > 0 && (
          <FileGroup title="Control-settings sheet" testId="stage-dynamics-sheet" outOfDate={stageOld || sheet!.state === 'stale'}>
            <div className="flex flex-wrap items-center gap-2">
              {sheetFiles.map(file => (
                <SheetFileButton key={file.name} project={project} file={file.name} sheetState={sheet!.state}
                  onStart={() => setFailure(null)} onFailure={setFailure} />
              ))}
            </div>
          </FileGroup>
        )}
        {failure && <span role="alert" data-testid="stage-dynamics-failure" className="text-[11px] text-danger">{failure}</span>}
      </div>
    </DownloadsRow>
  )
}

export default function StageDownloads({ row, project, assumptionRows }: {
  row: StageRow, project: string | null, assumptionRows: AssumptionRow[] | undefined,
}) {
  if (!project) return null
  if (row.stage === 'inputs') return <InputsDownloads row={row} project={project} rows={assumptionRows} />
  if (row.stage === 'ram' && hasRecord(row)) return <RamDownloads row={row} />
  if (row.stage === 'dynamics' && hasRecord(row)) return <DynamicsDownloads row={row} project={project} />
  if (row.stage === 'dispatch' && hasRecord(row)) return <DispatchDownloads row={row} />
  if (row.stage === 'report' && hasRecord(row)) {
    return <DownloadsRow row={row} testId="stage-report-downloads"><DownloadReport project={project} /></DownloadsRow>
  }
  return null
}
