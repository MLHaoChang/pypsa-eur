// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import type { DataTableProps } from '../contracts'

export function DataTable<Row>({ label, columns, rows, rowId, empty }: DataTableProps<Row>) {
  if (!rows.length) return <p>{empty.text}</p>
  return <table>
    <caption>{label}</caption>
    <thead><tr>{columns.map(column => <th key={column.id} scope="col">{column.label}</th>)}</tr></thead>
    <tbody>{rows.map(row => <tr key={rowId(row)}>{columns.map(column =>
      <td key={column.id}>{String(column.value(row) ?? '')}</td>,
    )}</tr>)}</tbody>
  </table>
}
