import { describe, expect, it } from 'vitest'
import { EYEBROW_EXCEPTIONS, PANEL_META } from './panelMeta'
import { SECTION_META } from './flowSections'
import type { SlidePanel } from '../store/uiStore'

describe('PANEL_META eyebrows (one name per section)', () => {
  const names = new Set(SECTION_META.map(s => s.label))
  it('is a flow section name unless the panel is a listed exception', () => {
    for (const [panel, meta] of Object.entries(PANEL_META)) {
      const exception = EYEBROW_EXCEPTIONS[panel as SlidePanel]
      if (exception !== undefined) expect(meta.eyebrow).toBe(exception)
      else expect(names, `${panel}: ${meta.eyebrow}`).toContain(meta.eyebrow)
    }
  })
  it('never repeats the title as its own eyebrow', () => {
    for (const meta of Object.values(PANEL_META)) expect(meta.eyebrow.toLowerCase()).not.toBe(meta.title.toLowerCase())
  })
  it('never names a mode', () => {
    for (const meta of Object.values(PANEL_META)) expect(meta.eyebrow).not.toMatch(/guided|expert/i)
  })
})
