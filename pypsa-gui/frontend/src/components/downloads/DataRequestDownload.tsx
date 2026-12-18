// "Download request list": the data-request workbook for the open assumptions. One component for its
// two homes (the Assumptions card's actions in Guided, the study-chain card's Downloads row in Expert),
// so the label, guard and error words cannot drift (DC 37 PR3, UX condition 1).
import { Btn } from '../PageKit'
import { studyChainApi, type AssumptionRow } from '../../api/studyChain'
import { downloadBlob } from '../../pages/results/shared'

export const DATA_REQUEST_ERROR = 'The request list could not be made. Try again in a moment.'

/** How many assumed inputs the request list would ask about. */
export const openRequestCount = (rows: AssumptionRow[] | undefined): number =>
  (rows ?? []).filter(r => r.provenance === 'assumed').length

export function DataRequestDownload({ project, openCount, testId, onError, onStart }: {
  project: string, openCount: number, testId: string, onError: (message: string) => void, onStart?: () => void,
}) {
  const download = async () => {
    onStart?.()
    try { downloadBlob('data-request.xlsx', await studyChainApi.downloadDataRequest(project)) }
    catch { onError(DATA_REQUEST_ERROR) }
  }
  return (
    <Btn type="button" data-testid={testId} disabled={openCount === 0} onClick={() => { void download() }}>
      Download request list
    </Btn>
  )
}
