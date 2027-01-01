export const foundValuesText = {
  title: 'Values found', use: 'Use', value: 'Value', file: 'In the file', where: 'Where', project: 'In the project now',
  apply: (count: number) => `Use ${count.toLocaleString('en')} values`, none: 'Use none',
  done: (count: number) => `Done. Used ${count.toLocaleString('en')} values.`, applying: 'Applying selected values…',
  hidden: (count: number) => `${count.toLocaleString('en')} selected values are outside the rows shown and are still included.`,
  dropped: (count: number) => `${count.toLocaleString('en')} selections were removed because those rows changed.`,
  yours: 'Yours', leftOut: (count: number) => `Left out (${count.toLocaleString('en')})`,
  all: 'Select all rows that do not need a look', filter: 'Filter values', showAll: 'Show all', noRows: 'Nothing was found.',
  contract: 'The server uses its own current list for selected ids and refuses unknown ids. Only values marked Yours come from this page.',
  state: { new: 'New', same: 'Already the same', replaces: 'Replaces current value', replaces_typed: 'Replaces your value', not_confirmed: 'Needs confirmation', quote_not_found: 'Quote not found', conflict: 'Choose a value to resolve this conflict' },
  leftReason: 'Reason',
}
