import { describe, expect, it, afterEach } from 'vitest'
import { canvasHex } from './themeColour'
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
