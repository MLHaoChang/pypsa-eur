// The FMECA workbook download, with its "no rows" reason. One component for its two homes (the FMECA
// section in Expert's Results, the Reliability card of the study chain), so the label, guard and error
// toast cannot drift (DC 37 PR3, UX condition 1).
import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import toast from 'react-hot-toast'
import { Download } from 'lucide-react'
import { Btn } from '../PageKit'
import { resultsApi } from '../../api/simulation'
import { useUIStore } from '../../store/uiStore'
import { nk } from '../../utils/queryKeys'
import { downloadBlob } from '../../pages/results/shared'

/** The FMECA rows, as the FMECA section reads them (one query key, so the card shares its cache). */
export function useFmeca(enabled = true) {
  const project = useUIStore(s => s.currentProject)
  return useQuery({
    queryKey: nk(project, 'results', 'fmeca'),
    queryFn: () => resultsApi.getFmeca(),
    retry: false, enabled,
  })
}

export function FmecaDownload({ rowCount, loading }: { rowCount: number, loading: boolean }) {
  const [busy, setBusy] = useState(false)
  const download = async () => {
    setBusy(true)
    try { downloadBlob('fmeca.xlsx', await resultsApi.getFmecaXlsx()) }
    catch { toast.error('The FMECA workbook could not be downloaded. Try again in a moment.') }
    finally { setBusy(false) }
  }
  return (
    <div className="flex items-center gap-2">
      {rowCount === 0 && !loading && (
        <span className="text-[9.5px] text-muted" data-testid="fmeca-download-reason">No rows to download yet</span>
      )}
      <Btn type="button" onClick={download} disabled={rowCount === 0 || busy}>
        <Download size={11} /> Download FMECA (.xlsx)
      </Btn>
    </div>
  )
}
