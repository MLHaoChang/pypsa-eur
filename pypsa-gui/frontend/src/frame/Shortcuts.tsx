// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import type { ShortcutsProps } from '../ui/contracts'
import { Dialog } from '../ui/Dialog'
import { Heading } from '../ui/Heading'

export function Shortcuts({ open, onClose, shortcuts }: ShortcutsProps) {
  const groups = [...new Set(shortcuts.map(s => s.group))]
  return (
    <Dialog closeBeside onClose={onClose} open={open} title="Keyboard shortcuts">
      <div className="flex flex-col gap-5">
        {groups.map(group => (
          <section key={group}>
            <Heading level={3} text={group} />
            <dl>
              {shortcuts.filter(s => s.group === group).map(s => (
                <div className="flex min-h-ui-row items-center justify-between gap-4 border-b border-line" key={s.label}>
                  <dt>{s.label}</dt>
                  <dd className="flex flex-none gap-1">
                    {s.keys.map(k => <kbd className="font-sans rounded-ui border border-control px-2 text-ui-small" key={k}>{k}</kbd>)}
                  </dd>
                </div>
              ))}
            </dl>
          </section>
        ))}
      </div>
    </Dialog>
  )
}
