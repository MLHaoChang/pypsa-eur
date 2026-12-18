// Phase 2 plan Task 5.5: the SoC bands (red < 20 %, amber < 80 %, green) and
// the loading bands, shared by the schematic and the 3D view.
import { afterEach, describe, expect, it } from 'vitest'
import { loadingColor, socColor } from './CanvasResultsContext'

describe('result colour bands', () => {
  it('socColor: the schematic\'s BESS bands', () => {
    expect(socColor(0)).toBe('var(--color-band-high)')
    expect(socColor(19.9)).toBe('var(--color-band-high)')
    expect(socColor(20)).toBe('var(--color-band-mid)')
    expect(socColor(79.9)).toBe('var(--color-band-mid)')
    expect(socColor(80)).toBe('var(--color-band-low)')
    expect(socColor(100)).toBe('var(--color-band-low)')
  })
  it('loadingColor: green below 50 %, amber below 90 %, red from 90 %', () => {
    expect(loadingColor(49.9)).toBe('var(--color-band-low)')
    expect(loadingColor(50)).toBe('var(--color-band-mid)')
    expect(loadingColor(89.9)).toBe('var(--color-band-mid)')
    expect(loadingColor(90)).toBe('var(--color-band-high)')
    expect(loadingColor(130)).toBe('var(--color-band-high)')
  })
})

describe('the bands read index.css tokens', () => {
  afterEach(() => { document.documentElement.style.removeProperty('--color-band-high'); delete document.documentElement.dataset.theme })
  it('resolves the token where the stylesheet sets it, per theme', () => {
    document.documentElement.dataset.theme = 'dark'
    document.documentElement.style.setProperty('--color-band-high', '#ff8b8b')
    expect(socColor(0)).toBe('#ff8b8b')
    expect(loadingColor(95)).toBe('#ff8b8b')
  })
})
