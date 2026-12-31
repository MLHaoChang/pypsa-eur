// SPDX-License-Identifier: MIT
import { libraryWords } from './library'

export const libraryCompareWords = {
  title: 'Compare',
  figures: 'Compare figures',
  figure: 'Figure',
  back: libraryWords.backLibrary,
  chooseAnother: 'Choose a second entry.',
  firstFour: 'Showing the first four entries.',
  missing: libraryWords.unknown,
  marks: libraryWords.marks,
  unknownEntry: 'Unknown entry',
  unreadable: libraryWords.unavailable,
  source: 'Source',
  sourceFor: (name: string) => `Source for ${name}`,
  remove: 'Remove',
  removeEntry: (name: string) => `Remove ${name}`,
  loadEntries: 'Loading entries…',
  entryReadError: 'The library entries could not be read.',
  loadYears: 'Loading values over the years…',
  yearsReadError: 'Values over the years could not be read for every entry.',
  noComparableYears: 'There are no comparable price series.',
  noFigures: 'There are no figures to compare.',
  retry: 'Try again',
  moneyYear: libraryWords.priceYear,
  projectionYear: libraryWords.projectionYear,
  rowStates: {
    same: 'Same',
    different: 'Different',
    'not comparable': 'Not comparable',
    incomplete: 'Incomplete',
  },
  costsLess: (year: number, name: string, divisor: string) =>
    `From ${year} ${name} costs less${divisor ? ` per ${divisor}` : ''}.`,
  calculation: 'Which one is better for your site needs a calculation.',
} as const
