// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import type { ValueListProps, ValueRow } from './contracts'
import { Assumed } from './Assumed'
import { TextLink } from './Button'
import { Field } from './Field'
import { Shown } from './Shown'
import { SourceMark } from './SourceMark'
import { StatusWord } from './StatusWord'
import { useWhy } from './Why'

/** Values to enter and values to read, in one list with the same columns. */
export function ValueList({ label, rows }: ValueListProps) {
  return (
    <div aria-label={label} role="group">
      {rows.map(({ kind, ...row }) => (kind === 'field'
        ? <Field key={row.id} {...row as Parameters<typeof Field>[0]} />
        : <ReadRow key={row.id} {...row as ValueRow} />))}
    </div>
  )
}

function ReadRow({ label, value, assumed, source, status, why, onChange }: ValueRow) {
  const { opener, box } = useWhy(why && { ...why, of: label })
  return (
    <div className="@container border-b border-grid text-ui text-text">
      <div className="grid min-h-ui-row grid-cols-2 items-center gap-x-3 py-0.5 @xl:grid-cols-[minmax(var(--ui-label),1fr)_3fr]">
        <div className="font-semibold">{label}{opener && <> {opener}</>}</div>
        <div className="flex flex-wrap items-center gap-3">
          <span className="mr-auto"><Shown {...value} /></span>
          {status && <StatusWord {...status} />}
          <Assumed count={assumed} />
          {source && <SourceMark {...source} of={label} />}
          {onChange && <TextLink ariaLabel={`Change ${label}`} label="Change" onClick={onChange} />}
        </div>
      </div>
      {box}
    </div>
  )
}
