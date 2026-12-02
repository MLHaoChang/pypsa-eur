import { describe, expect, it, afterEach } from 'vitest'
import { canvasHex, DARK_HEX } from './themeColour'
import { useUIStore } from '../store/uiStore'

describe('canvasHex follows a toggle in the same tick', () => {
  afterEach(() => useUIStore.getState().setTheme('light'))
  it('returns the new theme right after toggleTheme, before any effect runs', () => {
    useUIStore.getState().setTheme('light')
    expect(canvasHex('#16a34a')).toBe('#16a34a')
    useUIStore.getState().toggleTheme()
    expect(canvasHex('#16a34a')).toBe('#4ade80')
    useUIStore.getState().setTheme('light')
    expect(canvasHex('#16a34a')).toBe('#16a34a')
  })
})

describe('DARK_HEX partners', () => {
  it('no two light hexes share one dark partner, so two series stay apart in the dark theme', () => {
    const byPartner = new Map<string, string[]>()
    for (const [light, dark] of Object.entries(DARK_HEX)) byPartner.set(dark, [...(byPartner.get(dark) ?? []), light])
    expect([...byPartner].filter(([, l]) => l.length > 1)).toEqual([])
  })
})
