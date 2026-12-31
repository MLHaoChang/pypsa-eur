// SPDX-License-Identifier: MIT
import { libraryWords } from './library'

export const regionWords = {
  title: 'Values by region',
  value: 'Value',
  siteRegion: 'Site region',
  european: 'European value',
  unknown: libraryWords.unknown,
  loading: 'Loading regional values…',
  error: 'The regional values could not be read.',
  retry: 'Try again',
  empty: 'This equipment has no regional values.',
  moneyYear: libraryWords.priceYear,
  projectionYear: libraryWords.projectionYear,
  publishedRange: 'Published range',
  gridIncluded: 'Grid connection included',
  gridExcluded: 'Grid connection not included',
  gridUnknown: 'Grid connection not known',
} as const
