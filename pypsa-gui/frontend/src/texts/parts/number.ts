// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import type { EnteredNumber } from '../../utils/parseEnteredNumber'

export function enteredNumberMessage(answer: EnteredNumber): string | undefined {
  if (answer.kind === 'invalid') return 'Enter a valid number.'
  if (answer.kind === 'ambiguous') {
    return `“${answer.text}” can mean ${answer.whole} or ${answer.decimal}. Write it without the comma or with a point.`
  }
  if (answer.kind === 'number' && answer.readAs !== undefined) {
    return `Read as ${answer.readAs}, with a decimal point.`
  }
}
