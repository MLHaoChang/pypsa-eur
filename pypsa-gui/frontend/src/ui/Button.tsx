// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { useId, type MouseEvent, type ReactNode } from 'react'
import { ArrowLeft, Ellipsis, Minus, Plus, X } from 'lucide-react'
import type { ButtonProps, IconButtonProps, MainButtonProps, TextLinkProps } from './contracts'

const BASE = 'ui-focus inline-flex items-center gap-2 text-left font-semibold cursor-pointer aria-disabled:cursor-not-allowed'
const NEUTRAL = 'min-h-ui-control rounded-ui border border-control bg-bg px-ui-control-x text-ui whitespace-nowrap text-text aria-disabled:border-line aria-disabled:text-off'
const MAIN = 'min-h-ui-main rounded-ui bg-accent px-ui-main-x text-ui-main whitespace-nowrap text-on-accent aria-disabled:bg-off'
const LINK = 'min-h-ui-control text-ui text-text underline underline-offset-3 aria-disabled:text-off aria-disabled:no-underline'

/** The button under all of them. It stays reachable by keyboard when it cannot be used, and its reason stands in view below it. */
function Pressable({ look, children, main, ...p }: ButtonProps & { look: string; children: ReactNode; main?: boolean }) {
  const reasonId = useId()
  const click = (e: MouseEvent) => {
    if (p.disabled) e.preventDefault() // also keeps a submit button from sending its form
    else p.onClick()
  }
  return (
    // The same elements in both states: a new button would drop the keyboard focus.
    <span className={p.disabled ? 'inline-flex flex-col items-start gap-1' : 'contents'}>
      <button
        aria-controls={p.controls}
        aria-describedby={p.disabled ? reasonId : undefined}
        aria-disabled={p.disabled ? true : undefined}
        aria-expanded={p.expanded}
        aria-label={p.ariaLabel}
        className={`${BASE} ${look}`}
        data-main-button={main ? '' : undefined}
        onClick={click}
        type={p.type ?? 'button'}
      >
        {children}
      </button>
      {p.disabled && <span className="text-ui-small text-ink-600" id={reasonId}>{p.disabled}</span>}
    </span>
  )
}

export function Button(props: ButtonProps) {
  return <Pressable {...props} look={NEUTRAL}>{props.label}</Pressable>
}

/** The one red button of a screen (mainButtons.ts counts them). */
export function MainButton(props: MainButtonProps) {
  return <Pressable {...props} look={MAIN} main>{props.label}</Pressable>
}

export function TextLink(props: TextLinkProps) {
  if (props.href === undefined) return <Pressable {...props} look={LINK}>{props.label}</Pressable>
  // A link that cannot be used is no link: without an address it can't be followed.
  if (props.disabled) return <Pressable {...props} look={LINK} onClick={() => {}}>{props.label}</Pressable>
  return (
    <a aria-label={props.ariaLabel} className={`${BASE} ${LINK}`} href={props.href} onClick={props.onClick}>
      {props.label}
    </a>
  )
}

const ICONS = { close: X, plus: Plus, minus: Minus, back: ArrowLeft, more: Ellipsis }

export function IconButton({ icon, ...props }: IconButtonProps) {
  const Icon = ICONS[icon]
  return (
    <Pressable {...props} ariaLabel={props.ariaLabel ?? props.label} look="group/icon relative min-h-ui-control min-w-ui-control justify-center rounded-ui text-text aria-disabled:text-off">
      <Icon aria-hidden className="size-5" />
      <span
        aria-hidden
        className="pointer-events-none absolute top-full right-0 z-20 hidden rounded-ui border border-line bg-bg px-2 py-1 text-ui-small font-normal whitespace-nowrap text-text group-hover/icon:block group-focus-visible/icon:block"
      >
        {props.label}
      </span>
    </Pressable>
  )
}
