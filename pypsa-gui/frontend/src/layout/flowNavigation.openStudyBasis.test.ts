// DC COH 11: Guided's "See the full study basis ›" switches to Expert, so the
// Back pill names the card it left (UX rule #1757: a cross-mode link sets the
// Back pill with the origin card's own title).
import { beforeEach, expect, it } from 'vitest'
import { openStudyBasis } from './flowNavigation'
import { useUIStore } from '../store/uiStore'

beforeEach(() => {
  useUIStore.setState({
    flowReturn: null, uiMode: 'guided', activeSection: 'scenarios', activeSlidePanel: 'hubDesign',
    solverBlockRequest: null,
  })
})

it('opens the Study basis block in Expert and names the origin card', () => {
  openStudyBasis('What this study must meet')
  const ui = useUIStore.getState()
  expect(ui.uiMode).toBe('expert')
  expect(ui.solverBlockRequest).toBe('basis')
  expect(ui.flowReturn?.mode).toBe('guided')
  expect(ui.flowReturn?.label).toBe('What this study must meet')
})
