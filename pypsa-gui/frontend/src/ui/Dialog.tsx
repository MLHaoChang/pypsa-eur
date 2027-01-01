// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { Dialog as Shell } from '../components/Dialog'
import { Button, IconButton, MainButton } from './Button'
import type { DialogProps } from './contracts'
import { Heading } from './Heading'

/**
 * The look of the new design around the app's one accessible dialog, which keeps
 * the focus inside, closes on Escape and gives the focus back. That code moves
 * here when the last old page has let go of it.
 */
export function Dialog({ title, open, onClose, children, main, actions, closeBeside = false }: DialogProps) {
  return (
    <Shell
      aria-label={title}
      data-no-panel-close // a click in it is no click beside the open page
      dismissOnBackdrop={closeBeside}
      onClose={onClose}
      open={open}
      panelClassName="flex max-h-[90vh] w-full max-w-xl flex-col gap-4 overflow-auto rounded-ui-card border border-line bg-bg p-6 text-ui text-text"
    >
      <Heading aside={<IconButton icon="close" label="Close" onClick={onClose} />} level={2} text={title} />
      <div>{children}</div>
      {(main || actions) && (
        <div className="flex flex-wrap items-start justify-end gap-3">
          {actions?.map(a => <Button key={a.label} {...a} />)}
          {main && <MainButton {...main} />}
        </div>
      )}
    </Shell>
  )
}
