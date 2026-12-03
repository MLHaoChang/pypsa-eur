// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT

// The Expert home of the time-base fidelity view: a "Time base" block at the top of the Time Series
// panel. Folded by default (▸/▾); absent for a project that does not use linked days.
import { useState } from 'react'
import { NOT_LINKED_DETAIL } from '../../api/timeBaseFidelity'
import TimeBaseFidelity, { useTimeBaseFidelity } from './TimeBaseFidelity'

export default function TimeBaseBlock() {
  const q = useTimeBaseFidelity()
  const [open, setOpen] = useState(false)
  if (q.error?.status === 409 && q.error.message === NOT_LINKED_DETAIL) return null
  return (
    <div data-testid="time-base-block" className="shrink-0 border-b border-border bg-bg px-3 py-1.5">
      <button type="button" aria-expanded={open} data-testid="time-base-toggle"
        onClick={() => setOpen(o => !o)}
        className="text-[11px] font-semibold text-text underline underline-offset-2">
        {open ? '▾' : '▸'} Time base
      </button>
      {open && (
        <div className="mt-2 max-h-[60vh] overflow-y-auto pr-1">
          <TimeBaseFidelity mode="expert" />
        </div>
      )}
    </div>
  )
}
