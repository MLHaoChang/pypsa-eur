// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa-eur>
// SPDX-License-Identifier: MIT
import { yearText } from '../../../texts/parts/valueOverYears'
import type { YearPoint } from '../../contracts'
import { hasValue } from './geometry'

export function YearTable({ label, unit, points, heldWords, id }: {
  label: string; unit: string; points: readonly YearPoint[]; heldWords: string; id?: string
}) {
  const headers = [yearText.year, yearText.low, yearText.used, yearText.high, yearText.kind]
  return (
    <div className="overflow-x-auto" id={id}>
      <table className="w-full border-collapse text-ui-table tabular-nums">
        <caption className="sr-only">{yearText.table(label)}</caption>
        <thead className="bg-panel text-text">
          <tr>{headers.map((header, index) => (
            <th key={header} scope="col"
              className={`px-ui-field-x py-ui-tag-y ${index > 0 && index < 4 ? 'text-right' : 'text-left'}`}>
              {index > 0 && index < 4 && unit ? `${header} (${unit})` : header}
            </th>
          ))}</tr>
        </thead>
        <tbody>{points.map(({ year, low, value, high, kind }) => (
          <tr key={year} className="border-b border-line text-text">
            <td className="px-ui-field-x py-ui-tag-y">{year}</td>
            {[low, value, high].map((number, index) => (
              <td key={index} className="px-ui-field-x py-ui-tag-y text-right">{hasValue(number) ? number : yearText.missing}</td>
            ))}
            <td className="px-ui-field-x py-ui-tag-y">{kind === 'heldConstant' ? heldWords : yearText.kinds[kind]}</td>
          </tr>
        ))}</tbody>
      </table>
    </div>
  )
}
