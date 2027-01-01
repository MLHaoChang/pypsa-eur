// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://pypsa-eur.readthedocs.io>
// SPDX-License-Identifier: MIT
import { afterEach, expect, it } from 'vitest'
import { useUIStore } from './uiStore'

const initial = useUIStore.getState()
afterEach(() => useUIStore.setState(initial))

it('reports the current project rename even while its identity is provisional', () => {
  useUIStore.setState({ currentProject: 'Example', lastProjectId: 'Example' })
  useUIStore.getState().renameProject('Example', 'Renamed')
  expect(useUIStore.getState()).toMatchObject({
    currentProject: 'Renamed',
    lastProjectId: 'Renamed',
    projectRename: { from: 'Example', to: 'Renamed' },
  })
  useUIStore.getState().renameProject('Other', 'Also renamed')
  expect(useUIStore.getState()).toHaveProperty('projectRename', { from: 'Example', to: 'Renamed' })
})
