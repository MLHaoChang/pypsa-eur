// The Dynamics case downloads: a PSS/E or PowerFactory case zip per island critical hour, and the
// control-settings sheet's CSV and JSON. One button component each for its two homes (the Grid study
// results sections in Expert's Results, the Dynamics card of the study chain), so the labels, busy state
// and failure words cannot drift (DC 37 PR3c, UX condition 1).
import { useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { Btn } from '../PageKit'
import { campusApi, type ControlSettingsSheet, type SheetFile } from '../../api/campusElectrical'
import { bundleErrorMessage } from '../../api/projects'
import { downloadBlob } from '../../pages/results/shared'

export type CaseTool = 'psse' | 'powerfactory'

export const CASE_TOOL_WORDS: Record<CaseTool, { button: string, failure: string, title: string }> = {
  psse: {
    button: 'Download PSS/E case',
    failure: 'The PSS/E case could not be downloaded. Try again.',
    title: 'The .raw, .dyr, grid-forming converter parameters, README and manifest of this case, as a zip',
  },
  powerfactory: {
    button: 'Download PowerFactory case',
    failure: 'The PowerFactory case could not be downloaded. Try again.',
    title: 'The DGS file, the name map, the harmonic sources, the hour\'s load flow and the manifest of this case, as a zip',
  },
}

export function saveCaseZip(blob: Blob, bundle: string, tool: CaseTool) {
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = `${bundle}_${tool}.zip`
  document.body.appendChild(a)
  a.click()
  a.remove()
  URL.revokeObjectURL(url)
}

/** One case's download. `when` names the hour for the accessible name. A failure goes to `onFailure`, the home's own line. */
export function CaseDownloadButton({ tool, project, bundle, when, onStart, onFailure }: {
  tool: CaseTool, project: string, bundle: string, when: string, onStart?: () => void, onFailure: (message: string) => void,
}) {
  const [busy, setBusy] = useState(false)
  const words = CASE_TOOL_WORDS[tool]
  const download = async () => {
    setBusy(true)
    onStart?.()
    try {
      const { blob } = tool === 'psse' ? await campusApi.psseZip(project, bundle) : await campusApi.powerfactoryZip(project, bundle)
      saveCaseZip(blob, bundle, tool)
    } catch { onFailure(words.failure) }
    finally { setBusy(false) }
  }
  return (
    <Btn onClick={() => void download()} disabled={busy} aria-label={`${words.button}, ${when}`} title={words.title}>
      {words.button}
    </Btn>
  )
}

/** One file of the control-settings sheet (CSV or JSON). */
export function SheetFileButton({ project, file, sheetState, onStart, onFailure }: {
  project: string, file: SheetFile, sheetState: ControlSettingsSheet['state'] | undefined,
  onStart?: () => void, onFailure: (message: string) => void,
}) {
  const qc = useQueryClient()
  const [busy, setBusy] = useState(false)
  const download = async () => {
    setBusy(true)
    onStart?.()
    try {
      const { blob, state } = await campusApi.controlSettingsFile(project, file)
      downloadBlob(file, blob)
      // The run moved since the listing was read: show its state now, beside the file just saved.
      if (state !== sheetState) qc.invalidateQueries({ queryKey: ['campus-psse', project] })
    } catch (e) {
      onFailure(`${file} could not be downloaded. ${await bundleErrorMessage(e)}`)
    } finally { setBusy(false) }
  }
  return (
    <Btn onClick={() => void download()} disabled={busy} aria-label={`Download ${file}`} data-testid={`sheet-download-${file}`}>
      Download {file.endsWith('.csv') ? 'CSV' : 'JSON'}
    </Btn>
  )
}
