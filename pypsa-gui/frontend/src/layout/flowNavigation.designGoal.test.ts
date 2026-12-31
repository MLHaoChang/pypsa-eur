// The ways to the goal of the integrated design, and back from it.
import { beforeEach, expect, it } from 'vitest'
import { openCo2Limit, openDesignGoal, openEnsTarget, returnToOrigin } from './flowNavigation'
import { useDesignGoalStore } from '../store/designGoalStore'
import { useUIStore } from '../store/uiStore'
import { SHARED_CO2 } from '../pages/hubDesign/designGoalWords'

const ui = () => useUIStore.getState()
beforeEach(() => {
  useUIStore.setState({ uiMode: 'expert', activeSection: 'scenarios', activeSlidePanel: 'simparams', fieldDrawer: null, flowReturn: null, solverBlockRequest: null })
  useDesignGoalStore.setState({ edits: {}, request: null })
})

it('Back from the goal leads to the reliability goal it was opened from', () => {
  openDesignGoal(SHARED_CO2)
  expect([useDesignGoalStore.getState().request, ui().solverBlockRequest]).toEqual([SHARED_CO2, 'design_goal'])
  returnToOrigin()
  expect([ui().activeSlidePanel, ui().solverBlockRequest]).toEqual(['simparams', 'reliability'])
})

it('Back to another panel asks Solver settings for nothing', () => {
  useUIStore.setState({ activeSlidePanel: 'results' })
  openDesignGoal()
  useUIStore.setState({ solverBlockRequest: null })
  returnToOrigin()
  expect([ui().activeSlidePanel, ui().solverBlockRequest]).toEqual(['results', null])
})

it('Guided needs no Back inside section 8, and has one from another section', () => {
  useUIStore.setState({ uiMode: 'guided', activeSlidePanel: 'hubDesign' })
  openDesignGoal(SHARED_CO2)
  expect([useDesignGoalStore.getState().request, ui().flowReturn]).toEqual([SHARED_CO2, null])
  useUIStore.setState({ activeSection: 'readiness' })
  openDesignGoal(SHARED_CO2)
  expect([ui().flowReturn?.section, ui().activeSection]).toEqual(['readiness', 'scenarios'])
})

it('Guided keeps the way back to an open detail panel, also inside section 8', () => {
  useUIStore.setState({ uiMode: 'guided', activeSlidePanel: 'hubDesign', fieldDrawer: { section: 'assets', panel: null, component: 'Bus', entity: 'hub', field: 'v_nom' } })
  openDesignGoal(SHARED_CO2)
  expect(ui().flowReturn).not.toBeNull()
})

it('a link to the CO₂ limit and one to the ENS target name their own value', () => {
  openCo2Limit()
  expect(ui().solverBlockRequest).toBe('co2')
  openEnsTarget()
  expect(ui().solverBlockRequest).toBe('reliability')
})
