// SPDX-License-Identifier: MIT
import type { ReportDocument, ReportMeta } from '../../../../api/reports'

export const projectId = 'Example site'
export const reportId = 'example-report'

export const report: ReportDocument = {
  schema_version: 1, report_id: reportId, version: 3, title: 'Example commissioning report',
  language: 'en', created_at: '2026-08-26T13:30:00Z', evidence_hash: 'saved-evidence',
  mode: 'generated',
  sections: [
    {
      section_id: 'overview', heading: 'Overview', source: 'llm', status: 'ok',
      audit: { verified: [], unverified: ['13.75 MW', '8 units'] },
      blocks: [
        { type: 'paragraph', md: '# Findings\n\nMeasured 13.75 MW. See [report notes](https://example.invalid/report-notes) and ![Example image description](https://example.invalid/example.png).\n\nLiteral <b>printed words</b>.' },
        { type: 'bullets', items: ['Operating reserve', '8 units in the inventory.'] },
        { type: 'table_ref', table_id: 'dispatch', caption: 'Dispatch measurements' },
        { type: 'figure_ref', figure_id: 'layout', caption: 'Existing layout' },
        { type: 'callout', kind: 'disclosure', text: 'Measurements cover the first work shift.' },
        { type: 'field', key: 'Operating period', value: '06:00 to 14:00' },
      ],
    },
    {
      section_id: 'inspection', heading: 'Inspection', source: 'code', status: 'not_established',
      note: 'The inspection result was unavailable.', audit: { verified: [], unverified: [] }, blocks: [],
    },
    {
      section_id: 'follow-up', heading: 'Follow-up', source: 'user_edit', status: 'skipped',
      note: 'The follow-up was skipped for this version.', blocks: [],
      audit: { verified: [], unverified: [] },
    },
  ],
  tables: {
    dispatch: {
      table_id: 'dispatch', columns: ['Asset', 'Load'],
      rows: Array.from({ length: 501 }, (_, i) => [`Device ${i + 1}`, '2.0500 MW']),
      right_columns: [1],
    },
  },
  figures: { layout: { figure_id: 'layout', png_file: 'layout.png', caption: 'Layout from the calculation' } },
}

export const meta: ReportMeta = {
  report_id: reportId, title: report.title, created_at: report.created_at, updated_at: report.created_at,
  latest_version: 3, mode: report.mode, evidence_hash: report.evidence_hash,
} as ReportMeta
