// SPDX-License-Identifier: MIT

export const REPORT_VERSION_LIMIT = 200

export const reportViewWords = {
  title: 'Report',
  back: 'Back to reports',
  loading: 'Loading the report…',
  couldNotRead: 'The report could not be read.',
  retry: 'Try again',
  empty: 'This report has no sections.',
  contents: 'Contents',
  dateUnknown: 'Date not known',
  versionLimit: 'Showing the latest 200 versions.',
  version: (n: number) => `Version ${n}`,
  versions: 'Report version',
  compare: 'Compare versions',
  compareFrom: 'Compare from',
  compareWith: 'Compare with',
  onlyOne: 'This report has only one version.',
  differentVersions: 'Choose two different versions.',
  differences: 'Section changes',
  changesLoading: 'Loading section changes…',
  diffError: 'The section changes could not be read.',
  diffEmpty: 'This comparison has no sections.',
  section: 'Section',
  change: 'Change',
  changes: {
    unchanged: 'Unchanged',
    changed: 'Changed',
    added: 'Added',
    removed: 'Removed',
  },
  changeUnknown: 'Change not known',
  source: {
    llm: 'Written by the assistant',
    code: 'From the calculation',
    user_edit: 'Edited by you',
  },
  sourceUnknown: 'Writer not known',
  status: { ok: '', not_established: 'Not established', skipped: 'Skipped' },
  statusUnknown: 'Section status not known',
  callouts: { disclosure: 'Disclosure', gap: 'Gap', not_established: 'Not established' },
  inputsMatch: 'Inputs match this report.',
  inputsChanged: 'Inputs changed since this report.',
  inputsUnknown: 'Inputs not known for this report.',
  notChecked: 'Numbers not checked.',
  unverified: (count: number) => count === 1
    ? '1 number isn’t backed by the calculation.'
    : `${count} numbers aren’t backed by the calculation.`,
  unverifiedLabel: (value: string) => `${value}, not backed by the calculation`,
  unsupported: 'This part can’t be shown here.',
  tableMissing: 'This table is missing.',
  figureMissing: 'This figure is missing.',
  figureError: 'The figure could not be loaded.',
  figureHistory: (version: number) => `This picture may be from a newer version of the report. The text and tables are from version ${version}.`,
  downloadFigureHistory: 'Pictures in this file may be from a newer version.',
  figure: 'Report figure',
  table: 'Report table',
  rowsLeft: (count: number) => `${count} more ${count === 1 ? 'row' : 'rows'}.`,
  downloads: 'Download report',
  word: 'Download Word',
  pdf: 'Download PDF',
  busy: 'Preparing download…',
  exportError: 'The report could not be downloaded.',
} as const

export function ownWord(labels: Readonly<Record<string, string>>, key: unknown, fallback: string) {
  return typeof key === 'string' && Object.prototype.hasOwnProperty.call(labels, key) ? labels[key] : fallback
}
