// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import type { ShownValue } from './contracts'

/** A value with its unit; a missing one says so and is never 0. */
export function Shown({ text, unit }: ShownValue) {
  if (text === null) return <span className="font-normal text-ink-600">not calculated</span>
  return <>{text}{unit && <> {unit}</>}</>
}
