// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import type { Shortcut } from '../ui/contracts'
import { isMacPlatform } from '../utils/platformKeys'

// The one table of the app's keys. The handlers ask it, and `?` shows it, so
// that the list never names a key that does nothing.

interface Key {
  key: string
  /** With Ctrl, or ⌘. */
  ctrl?: true
  /** Works in a text field too. */
  whileTyping?: true
  label: string
  group: string
  /** Only where today's sidebar is in sight. */
  sidebar?: true
}

const TABLE = {
  search: { key: 'k', ctrl: true, label: 'Search for a function, a project or a value', group: 'Find and ask' },
  projects: { key: 'p', ctrl: true, label: 'Switch to another project', group: 'Find and ask' },
  // Its own message field is where it is closed from most often.
  assistant: { key: 'j', ctrl: true, whileTyping: true, label: 'Open or close the assistant', group: 'Find and ask' },
  save: { key: 's', ctrl: true, label: 'Save the project', group: 'Project' },
  undo: { key: 'z', ctrl: true, label: 'Undo the last change', group: 'Project' },
  close: { key: 'Escape', label: 'Close the open page or comparison', group: 'View' },
  select: { key: 'v', label: 'On the map: select and move', group: 'View' },
  connect: { key: 'c', label: 'On the map: connect two parts', group: 'View' },
  sidebar: { key: '[', label: 'Fold or unfold the sidebar', group: 'View', sidebar: true },
  sidebarToo: { key: '\\', ctrl: true, label: 'Fold or unfold the sidebar, second key', group: 'View', sidebar: true },
  help: { key: '?', label: 'Show this list', group: 'View' },
} satisfies Record<string, Key>

export type KeyId = keyof typeof TABLE
export const KEYS: Readonly<Record<KeyId, Key>> = TABLE

/** Fields where a key writes nothing: a switch of the header must not turn the keys off. */
const NO_TEXT = new Set(['radio', 'checkbox', 'button', 'submit', 'range'])

/** The user writes text there. */
export function isTyping(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false
  if (target instanceof HTMLInputElement) return !NO_TEXT.has(target.type)
  return target.tagName === 'TEXTAREA' || !!target.isContentEditable
}

/** The key was hit, also in a text field: for a key whose browser action must never happen. */
export function isKey(e: KeyboardEvent, id: KeyId): boolean {
  const { key, ctrl } = KEYS[id]
  // Lower case, for Caps Lock. The browser filling in a form sends an event without a key.
  if (e.key?.toLowerCase() !== key.toLowerCase()) return false
  // With Shift the keys are the browser's own.
  if (ctrl) return (e.ctrlKey || e.metaKey) && !e.shiftKey
  // Many keyboards have '[' on AltGr, which Windows can report as Ctrl and Alt, or on Option on a Mac.
  if (key === '[' && (e.getModifierState('AltGraph') || (isMacPlatform() && e.altKey && !e.ctrlKey && !e.metaKey))) return true
  return !((e.ctrlKey || e.metaKey || e.altKey) && /^[a-z[]$/.test(key))
}

/** The key was hit and counts. */
export const pressed = (e: KeyboardEvent, id: KeyId): boolean =>
  isKey(e, id) && (!!KEYS[id].whileTyping || !isTyping(e.target))

/** A key as people read it, with ⌘ on a Mac. */
export const keysOf = (id: KeyId): string[] => {
  const { key, ctrl } = KEYS[id]
  return [...(ctrl ? [isMacPlatform() ? '⌘' : 'Ctrl'] : []), key === 'Escape' ? 'Esc' : key.toUpperCase()]
}

/** The table as people read it. */
export const shortcuts = (withSidebar = true): readonly Shortcut[] =>
  (Object.keys(KEYS) as KeyId[])
    .filter(id => withSidebar || !KEYS[id].sidebar)
    .map(id => ({ keys: keysOf(id), label: KEYS[id].label, group: KEYS[id].group }))
