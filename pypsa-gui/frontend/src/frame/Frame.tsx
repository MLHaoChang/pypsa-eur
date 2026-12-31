// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import type { FrameProps } from '../ui/contracts'

const MAIN = 'main-content'

/** Puts the focus on the page itself, past header and steps. */
export const focusPage = (): void => document.getElementById(MAIN)?.focus()

/**
 * The frame around every page: skip link, header, bands, steps, page, assistant.
 * Its attribute `data-size` gives every shared part inside its Guided or Expert
 * size; only the header keeps one size.
 */
export function Frame({ mode, header, steps, bands, toolbar, statusBar, assistant, fill, children }: FrameProps) {
  const expert = mode === 'expert'
  return (
    <div className="flex h-screen flex-col overflow-hidden bg-bg text-text" data-size={mode}>
      <a
        className="ui-focus sr-only rounded-ui bg-bg text-ui font-semibold text-text focus:not-sr-only focus:absolute focus:top-2 focus:left-2 focus:z-50 focus:px-4 focus:py-2"
        href={`#${MAIN}`}
        onClick={e => { e.preventDefault(); focusPage() }}
      >
        Skip to main content
      </a>
      {header}
      {expert && toolbar}
      {/* Always there: a live region that arrives together with its text is often not read. */}
      <div className="flex-none" role="status">{bands}</div>
      <div className="relative flex min-h-0 flex-1">
        {steps}
        <main
          className={`flex min-w-0 flex-1 flex-col outline-none ${fill ? 'overflow-hidden' : 'overflow-y-auto text-ui'}`}
          id={MAIN}
          tabIndex={-1}
        >
          {fill ? children : <div className="mx-auto w-full max-w-ui-page px-10 pt-8 pb-15">{children}</div>}
        </main>
        {assistant}
      </div>
      {expert && statusBar}
    </div>
  )
}
