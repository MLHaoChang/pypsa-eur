// Every place that saves a file from the page (E8-43). Figures of a run leave the page only through
// `downloadCSV`, `downloadSVG` and `downloadPNG`, which say when they are out of date, or as a file of a
// server route, which `backend/tests/test_exports_say_out_of_date.py` holds to the same. A new place fails
// here until it is entered with which of these it is.
import { describe, expect, it } from 'vitest'

const FILES = import.meta.glob('./**/*.{ts,tsx}', { query: '?raw', import: 'default', eager: true }) as Record<string, string>
const SAVES = /\.download\s*=(?!=)|\bdownloadBlob\(|\bdownloadJSON\(/

const ROUTE = 'a file of a server route'
const INPUT = 'inputs or a template, no result'
const SAVED_FROM: Record<string, string> = {
  'components/GridComplianceSection.tsx': ROUTE,
  'components/downloads/CampusCaseDownloads.tsx': ROUTE,
  'components/downloads/DataRequestDownload.tsx': ROUTE,
  'components/downloads/FmecaDownload.tsx': ROUTE,
  'components/downloads/ResultsWorkbookDownload.tsx': ROUTE,
  'components/series/SeriesKit.tsx': INPUT,
  'components/workbook/WorkbookChatCard.tsx': INPUT,
  'layout/sidebar/ResultsWorkbookPicker.tsx': ROUTE,
  'pages/GridspinePanel.tsx': ROUTE,
  'pages/ImportExport.tsx': ROUTE,
  'pages/LoadProfileManager.tsx': INPUT,
  'pages/ModelHorizon.tsx': INPUT,
  'pages/TimeSeriesManager.tsx': INPUT,
  'pages/hubDesign/DownloadReport.tsx': ROUTE,
  'pages/hubDesign/cards/LoadSmoothingCard.tsx': `${ROUTE}, or a window the server refuses once the run is out of date`,
  'pages/reports/ReportViewer.tsx': ROUTE,
  'pages/results/EhReferenceDesignPanel.tsx': 'the study report as the server sends it, with its own freshness',
  'pages/results/EquipmentScheduleTab.tsx': ROUTE,
  'pages/results/ExportsTab.tsx': ROUTE,
  'pages/results/asset/exportPng.ts': 'downloadPNG itself',
  'pages/results/shared.tsx': 'downloadCSV and downloadSVG themselves',
  'site3d/sceneExport.ts': 'the site as drawn, no result',
  'utils/projectActions.ts': 'the whole project, marked when it is opened again',
}

describe('files saved from the page', () => {
  it('are all entered with why they never pass an earlier run off as current', () => {
    const saving = Object.entries(FILES)
      .map(([path, text]) => [path.replace(/^\.\//, ''), text] as const)
      .filter(([path, text]) => !/\.test\.|testHelpers/.test(path) && SAVES.test(text))
      .map(([path]) => path)
    expect(saving.length).toBeGreaterThan(10)
    expect(saving.sort()).toEqual(Object.keys(SAVED_FROM).sort())
  })
})
