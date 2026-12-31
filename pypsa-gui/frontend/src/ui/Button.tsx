// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { useId, type MouseEvent, type ReactNode } from 'react'
import { ArrowLeft, Ellipsis, Minus, Plus, X } from 'lucide-react'
import type { ButtonProps, IconButtonProps, MainButtonProps, TextLinkProps } from './contracts'

const BASE = 'ui-focus group relative inline-flex items-center gap-2 text-left font-semibold cursor-pointer aria-disabled:cursor-not-allowed'
const NEUTRAL = 'min-h-ui-control rounded-ui border border-control bg-bg px-ui-control-x text-ui whitespace-nowrap text-text aria-disabled:border-line aria-disabled:text-off'
const MAIN = 'min-h-ui-main rounded-ui bg-accent px-ui-main-x text-ui-main whitespace-nowrap text-on-accent aria-disabled:bg-off'
const LINK = 'min-h-ui-control text-ui text-text underline underline-offset-3 aria-disabled:text-off aria-disabled:no-underline'

/** Why something cannot be used: spoken with it, and in view on hover and on keyboard focus. */
function Reason({ id, text }: { id: string; text: string }) {
  return (
    <span
      aria-hidden // out of the button's name; aria-describedby still reads it
      className="pointer-events-none absolute top-full left-0 z-20 mt-1 w-max max-w-xs rounded-ui border border-line bg-bg px-2 py-1 text-ui-small font-normal whitespace-normal text-text opacity-0 group-hover:opacity-100 group-focus-visible:opacity-100"
      id={id}
    >
      {text}
    </span>
  )
}

/** The button under all of them. It stays reachable by keyboard when it cannot be used, so that its reason can be read. */
function Pressable({ look, children, main, ...p }: ButtonProps & { look: string; children: ReactNode; main?: boolean }) {
  const reasonId = useId()
  const click = (e: MouseEvent) => {
    if (p.disabled) e.preventDefault() // also keeps a submit button from sending its form
    else p.onClick()
  }
  return (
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
      {p.disabled && <Reason id={reasonId} text={p.disabled} />}
    </button>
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
    <Pressable {...props} ariaLabel={props.ariaLabel ?? props.label} look="min-h-ui-control min-w-ui-control justify-center rounded-ui text-text aria-disabled:text-off">
      <Icon aria-hidden className="size-5" />
    </Pressable>
  )
}
