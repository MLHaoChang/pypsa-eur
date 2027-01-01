// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
export const guidedLimits = {
  title: 'What must never be exceeded?',
  subtitle: 'Limits every design must keep.',
  settings: 'Technical limits',
  next: 'Next: CO2 and sustainability',
  back: 'Back',
  defaults: 'Use the defaults and go on',
  questions: ['Explain these limits', 'What if a cable is too small?'],
  more: 'More',
  expertDetails: 'Expert values available in this step',
  noExpertDetails: 'No individual expert values are available in this step.',
  voltageOrder: 'Lowest voltage must be below highest voltage.',
  powerFactorRange: 'Enter two numbers from 0 to 1, lowest first.',
  number: 'Enter a number or clear the field.',
} as const
