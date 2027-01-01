// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { guidedMoney as words } from '../../../texts/pages/guidedMoney'
import type { GuidedMoneyData, Value } from './shape'

function figure(id: string, label: string, value: string | null, unit?: string): Value {
  return { id, label, value, unit, input: { type: 'number' }, source: 'assumed' }
}

/** Illustration from the approved boards. Never used to supply defaults to a real project. */
export const exampleMoney: GuidedMoneyData = {
  keepLow: 'investment',
  years: [2027, 2030, 2035],
  investmentLimit: { 2027: null, 2030: null, 2035: null },
  currency: 'EUR',
  moneyYear: 2025,
  main: [
    { ...figure('interest', words.interest, '7', '% a year'), why: 'A higher interest rate gives future savings less weight.' },
    { ...figure('inflation', words.inflation, '2', '% a year'), why: 'Inflation changes how prices rise over the years.' },
    { ...figure('tax', words.tax, '25', '% of yearly profit'), why: 'Tax changes what is left of the yearly profit.' },
    { ...figure('grants', words.grants, '0'), source: 'template', why: 'A grant reduces what you have to pay.' },
    { ...figure('yearlyCostLimit', words.yearlyCostLimit, null), source: 'template', why: 'This caps what the design may cost in a year.' },
  ],
  more: [
    { id: 'loans', label: words.loans, summary: words.loanSummary, assumed: 4, values: [figure('loanShare', words.loanShare, '60', '%')] },
    { id: 'upkeep', label: words.paymentYear, summary: words.upkeepSummary, assumed: 2, values: [figure('upkeep', words.upkeep, '2', '% a year')] },
    { id: 'taxDates', label: words.taxAndDates, summary: words.writeOffSummary, assumed: 2, values: [figure('writeOff', words.writeOff, '20', 'years')] },
    { id: 'owner', label: words.ownerGroup, summary: words.ownerSummary, assumed: 0, values: [
      { id: 'owner', label: words.equipmentOwner, value: 'you', input: { type: 'text' }, source: 'template' },
    ] },
  ],
  expertCount: 30,
  needed: [],
}
