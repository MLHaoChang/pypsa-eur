import { afterEach, describe, expect, it } from 'vitest'
import { openPowerQuality, openStageInputs, POWER_QUALITY_TARGET, STAGE_INPUT_HOME } from './flowNavigation'
import { useUIStore } from '../store/uiStore'

afterEach(() => useUIStore.setState({ uiMode: 'guided', fieldDrawer: null, flowReturn: null, activeSection: null } as never))

describe('study chain stage openers (DC 36)', () => {
  it('has one home for the inputs and the time base, and none for the other stages', () => {
    expect(STAGE_INPUT_HOME).toEqual({
      inputs: { section: 'project', label: 'Project inputs' },
      time_base: { section: 'scenarios', panel: 'simparams', label: 'Time base' },
    })
  })

  it('opens the time base in place in Guided, without flipping the mode or setting the Back pill', () => {
    useUIStore.setState({ uiMode: 'guided' } as never)
    openStageInputs('time_base')
    const ui = useUIStore.getState()
    expect(ui.uiMode).toBe('guided')
    expect(ui.fieldDrawer).toMatchObject({ section: 'scenarios', panel: 'simparams' })
  })

  it('opens the inputs through the section in Expert, with the Back pill', () => {
    useUIStore.setState({ uiMode: 'expert' } as never)
    openStageInputs('inputs')
    const ui = useUIStore.getState()
    expect(ui.uiMode).toBe('expert')
    expect(ui.activeSection).toBe('project')
    expect(ui.flowReturn).not.toBeNull()
  })

  it('ignores a stage with no input home', () => {
    useUIStore.setState({ uiMode: 'expert' } as never)
    openStageInputs('ram')
    expect(useUIStore.getState().flowReturn).toBeNull()
  })

  it('opens power quality under the loads in Guided and in its panel in Expert', () => {
    useUIStore.setState({ uiMode: 'guided' } as never)
    openPowerQuality()
    expect(useUIStore.getState().activeSection).toBe('loads')
    useUIStore.setState({ uiMode: 'expert' } as never)
    openPowerQuality()
    expect(useUIStore.getState().activeSection).toBe(POWER_QUALITY_TARGET.section)
  })
})
