// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { stateText as words } from '../../texts/parts/states'
import { Band } from '../Band'
import type { OutOfDateProps } from '../contracts'

export function OutOfDate({ changed, calculate }: OutOfDateProps) {
  const text = [words.outOfDate, ...changed].join('. ')
  return (
    <div aria-label={text} className="wrap-anywhere" role="status">
      <Band kind="outOfDate" main={calculate} text={text} />
    </div>
  )
}
