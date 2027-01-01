// SPDX-License-Identifier: MIT
import { libraryWords } from './library'

const packFigureLabels: Readonly<Record<string, string>> = {
  'investment.lifetime': 'Lifetime',
  'investment.overnight': 'Overnight cost',
  'investment.fom_share': 'Fixed operation and maintenance',
  'investment.vom': 'Variable operation and maintenance',
  'investment.efficiency': 'Efficiency',
  'stack.lifetime': 'Stack lifetime',
  'stack.overnight': 'Stack overnight cost',
  'bop.lifetime': 'Balance of plant lifetime',
  'bop.overnight': 'Balance of plant overnight cost',
  'power.lifetime': 'Power part lifetime',
  'power.overnight': 'Power part overnight cost',
  'energy.lifetime': 'Energy part lifetime',
  'energy.overnight': 'Energy part overnight cost',
}

export const libraryCompareWords = {
  title: 'Compare',
  figures: 'Compare figures',
  figure: 'Figure',
  packFigure: (part: string | undefined, fallback: string) =>
    part && Object.prototype.hasOwnProperty.call(packFigureLabels, part) ? packFigureLabels[part] : fallback,
  back: libraryWords.backLibrary,
  chooseAnother: 'Choose a second entry.',
  firstFour: 'Showing the first four entries.',
  missing: libraryWords.unknown,
  notGiven: 'Not given for this entry',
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
  costsLess: (year: number, quantity: string, cheaper: string, other: string, divisor: string) =>
    `From ${year} the ${quantity} for “${cheaper}” is lower than for “${other}”${divisor ? `, per ${divisor}` : ''}.`,
  basedOnAssumptions: 'Based on assumed values.',
  centralProjection: (unit: string) => `Central projection of each price · ${unit}`,
  splitInvestment: (name: string) => `${name}: The price of this entry is split into parts, so it is not in the chart.`,
  calculation: 'Which one is better for your site needs a calculation.',
} as const
