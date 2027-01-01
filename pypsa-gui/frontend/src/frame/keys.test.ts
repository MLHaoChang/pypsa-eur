// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { describe, expect, it, onTestFinished, vi } from 'vitest'
import { KEYS, isKey, pressed, shortcuts, type KeyId } from './keys'

const IDS = Object.keys(KEYS) as KeyId[]

function hit(id: KeyId, target: Element, more: KeyboardEventInit = {}): KeyboardEvent {
  let event!: KeyboardEvent
  target.addEventListener('keydown', e => { event = e as KeyboardEvent }, { once: true })
  target.dispatchEvent(new KeyboardEvent('keydown', { key: KEYS[id].key, ctrlKey: !!KEYS[id].ctrl, bubbles: true, ...more }))
  return event
}
const field = (tag: string, type?: string) => {
  const el = document.createElement(tag)
  if (type) (el as HTMLInputElement).type = type
  return el
}

describe('the table of keys', () => {
  it.each(IDS)('%s has a handler that asks the table', id => {
    const handlers = ['App.tsx', 'frame/useSave.ts', 'layout/AppHeader.tsx', 'components/ChatPanel.tsx', 'layout/Sidebar.tsx']
      .map(f => readFileSync(join(__dirname, '..', f), 'utf8')).join('\n')
    expect(handlers).toMatch(new RegExp(`(pressed|isKey)\\(e, '${id}'\\)`))
  })

  it.each(IDS)('%s counts on the page, and only its own key', id => {
    const e = hit(id, document.body)
    expect(IDS.filter(other => pressed(e, other))).toEqual([id])
  })

  it.each(IDS)('%s counts while typing only if the table says so', id => {
    const editable = field('div')
    // jsdom has no isContentEditable.
    Object.defineProperty(editable, 'isContentEditable', { value: true })
    for (const el of [field('input'), field('input', 'number'), field('textarea'), editable]) {
      expect(pressed(hit(id, el), id)).toBe(!!KEYS[id].whileTyping)
      expect(isKey(hit(id, el), id)).toBe(true)
    }
    expect(pressed(hit(id, field('input', 'radio')), id)).toBe(true)
  })

  it('takes ⌘ and Caps Lock, and leaves the keys with Shift to the browser', () => {
    expect(pressed(hit('save', document.body, { ctrlKey: false, metaKey: true }), 'save')).toBe(true)
    expect(pressed(hit('save', document.body, { key: 'S' }), 'save')).toBe(true)
    expect(pressed(hit('save', document.body, { key: 'S', shiftKey: true }), 'save')).toBe(false)
    expect(pressed(hit('save', document.body, { ctrlKey: false }), 'save')).toBe(false)
    expect(pressed(hit('help', document.body, { shiftKey: true }), 'help')).toBe(true)
  })

  it('leaves a letter with Ctrl, ⌘ or Alt alone, as in copy and paste', () => {
    for (const more of [{ ctrlKey: true }, { metaKey: true }, { altKey: true }]) {
      expect(pressed(hit('connect', document.body, more), 'connect')).toBe(false)
      expect(pressed(hit('select', document.body, more), 'select')).toBe(false)
      expect(pressed(hit('sidebar', document.body, more), 'sidebar')).toBe(false)
    }
    expect(pressed(hit('connect', document.body, { key: 'C' }), 'connect')).toBe(true)
  })

  it('takes [ typed with AltGr, which Windows reports as Ctrl and Alt', () => {
    const altGr = { ctrlKey: true, altKey: true, modifierAltGraph: true }
    expect(pressed(hit('sidebar', document.body, altGr), 'sidebar')).toBe(true)
    expect(pressed(hit('connect', document.body, altGr), 'connect')).toBe(false)
  })

  it('takes [ typed with Option on a Mac', () => {
    vi.spyOn(navigator, 'platform', 'get').mockReturnValue('MacIntel')
    onTestFinished(() => { vi.restoreAllMocks() })
    expect(pressed(hit('sidebar', document.body, { altKey: true }), 'sidebar')).toBe(true)
    expect(pressed(hit('sidebar', document.body, { altKey: true, metaKey: true }), 'sidebar')).toBe(false)
  })

  it('takes the event without a key that the browser sends when it fills in a form', () => {
    const e = new Event('keydown') as KeyboardEvent
    expect(IDS.filter(id => isKey(e, id))).toEqual([])
  })

  it('shows every key once', () => {
    expect(shortcuts().map(s => s.keys.join(' + '))).toEqual(['Ctrl + K', 'Ctrl + P', 'Ctrl + J', 'Ctrl + S', 'Ctrl + Z', 'Esc', 'V', 'C', '[', 'Ctrl + \\', '?'])
    expect(shortcuts(false).map(s => s.keys.join(' + '))).toEqual(['Ctrl + K', 'Ctrl + P', 'Ctrl + J', 'Ctrl + S', 'Ctrl + Z', 'Esc', 'V', 'C', '?'])
  })
})
