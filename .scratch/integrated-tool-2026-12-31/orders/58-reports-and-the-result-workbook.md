# Reports and the result workbook

## Order (page lead, 31 December 2026; read on master afd1f0c6; shared rules in `../page-orders.md`)

**Files today:** `pages/ReportsPanel.tsx` (370), `pages/reports/` (`ReportViewer.tsx` 501, `GenerateReportDialog.tsx` 409, `MappingPlanEditor.tsx` 407, `SectionCard.tsx` 389, `SectionComments.tsx` 335, `RoundTripPanel.tsx` 284, `TemplatePicker.tsx`, `ReportJobStrip.tsx`, `VersionDiffView.tsx`, `DocxPreview.tsx`, `highlightUnverified.ts`, `useReportJob.ts`), `pages/hubDesign/DownloadReport.tsx`, `pages/results/ExportsTab.tsx`, `reportCharts.ts`, `layout/sidebar/ResultsWorkbookPicker`, `pages/decision/ReportStep.tsx`, `DecisionStudiesEntry.tsx`, `pages/results/investment/businessCaseReport.ts`; guard `exportsSayOutOfDate.guard.test.ts`.

**New in `pages/project/reports/` (Project: Reports) with one door from the result page**

| Part | Props and data | Functions | Replaces, deleted in the same slice |
|---|---|---|---|
| `ReportList` | reports and their versions with date, result they were made from, and whether that result is still current; open, delete; earlier quick studies and their question library | G46, C27 | `ReportsPanel.tsx`, `DecisionStudiesEntry.tsx` |
| `NewReport` | from the current result without AI, or AI-written; own Word template with sections mapped; follow the job, stop it, write one section again | G47, G48, G49, G51 | `GenerateReportDialog.tsx`, `TemplatePicker.tsx`, `MappingPlanEditor.tsx`, `ReportJobStrip.tsx` |
| `ReportView` | sections with their figures from the result record (task 12); numbers that are not backed by the record marked, with the evidence; add a result chart; comments per section and their answers; the decision report and option case | G54, G55, C26 | `ReportViewer.tsx`, `SectionCard.tsx`, `SectionComments.tsx`, `DocxPreview.tsx`, `pages/decision/ReportStep.tsx` |
| `Versions` | download as Word or PDF; upload an edited Word copy as the next version; compare two versions | G50, G52, G53 | `RoundTripPanel.tsx`, `VersionDiffView.tsx`, `DownloadReport.tsx` |
| `Downloads` | the result workbook, with one sheet set per scenario once branches store differences (task 37); tables as CSV per result page; failure-mode workbook; energy-flow CSV | G56, G58 | `ExportsTab.tsx` result part, `ResultsWorkbookPicker` |
| way back | from any Expert page to the result it belongs to | G71 | `layout/FlowReturnButton.tsx` use for results |

**States (never hidden):** no result to report (says what to calculate); report made from a result that is now out of date ("made from the result of <date>, inputs changed since": no silent refresh); job running, stopped, failed with cause; a section "not established" with its note; a number not backed by the record; a template whose sections could not be mapped; an edited copy that could not be read (nothing overwritten); a download refused with the reason; view only (read and download, no new version, no delete).

**Tests** (R9, R10): the report's figures equal the result page's for three templates (verdict, hours, investment, count of assumed values, the figure without end value); a file made from an out-of-date result says so inside the file, and every place that saves a file is listed in `exportsSayOutOfDate.guard` with its reason; only whole number tokens that the record does not back are marked; app-written sections offer no rewrite; a refused upload changes nothing; the workbook's sheets equal the tables on screen; deleting asks first; a viewer cannot create or delete.

**Pictures:** list, new report, a report with a marked number and a comment, version compare, downloads; out of date; both themes.

**Slices:** (1) `ReportList`, `Downloads`; deletes `ReportsPanel.tsx` and the workbook picker, about 1,200; (2) `NewReport` with the job, about 1,400; (3) `ReportView` with marks, charts, comments; deletes `ReportViewer.tsx`, about 1,500; (4) `Versions`, templates mapped, about 1,300 (Security: upload); (5) workbook with scenarios, after task 37, about 800.

**Waits for:** task 53 and task 12 for the figures; task 43 for the project pages' frame; task 37 for slice 5.

**Depends on the owner's approval of the redrawn pages:** where reports stand (project page and the door from the result), the look of a section and of the version compare. Equal figures and "says out of date in the file" do not.

**Checked against the redrawn pages (`prototype-v2` and `pictures-v2`, 31 December; not approved yet):** drawn only as the red button "Make a report" on the result and the tab Reports of the project page; no picture of the report dialog yet.
