// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { beforeEach, describe, expect, it } from 'vitest'
import { useUIStore } from './uiStore'

// UX-EASIER-1 (issue 09): one name for the open project everywhere.
describe('the shown project name follows the open project', () => {
  beforeEach(() => {
    localStorage.clear()
    useUIStore.setState({ currentProject: null, projectName: 'Unnamed Network' })
  })

  it('takes the opened project’s name', () => {
    useUIStore.getState().setCurrentProject('Harbour data centre')
    expect(useUIStore.getState().projectName).toBe('Harbour data centre')
  })

  it('says Untitled when the project is closed', () => {
    useUIStore.getState().setCurrentProject('Harbour data centre')
    useUIStore.getState().setCurrentProject(null)
    expect(useUIStore.getState().projectName).toBe('Untitled')
  })

  it('keeps a name set afterwards (an import names its own network)', () => {
    useUIStore.getState().setCurrentProject(null)
    useUIStore.getState().setProjectName('My CSV import')
    expect(useUIStore.getState().projectName).toBe('My CSV import')
  })
})
