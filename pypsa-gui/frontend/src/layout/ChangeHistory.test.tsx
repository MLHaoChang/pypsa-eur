import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { changelogApi } from '../api/changelog'
import { useUIStore } from '../store/uiStore'
import { ChangeHistory } from './BottomPanel'

describe('ChangeHistory on a project switch', () => {
  it('drops the last project’s entries at once and disables Clear', async () => {
    const entry = { id: 1, timestamp: '2026-01-01T00:00:00Z', action: 'add', component_type: 'Bus', name: 'old-bus', description: '' }
    vi.spyOn(changelogApi, 'getAll')
      .mockResolvedValueOnce([entry] as never)
      .mockImplementation(() => new Promise(() => {}))
    useUIStore.setState({ currentProject: 'first' })
    render(
      <QueryClientProvider client={new QueryClient()}>
        <ChangeHistory />
      </QueryClientProvider>,
    )
    await screen.findByText('old-bus')
    act(() => useUIStore.setState({ currentProject: 'second' }))
    expect(screen.queryByText('old-bus')).toBeNull()
    expect((screen.getByTitle('Clear history') as HTMLButtonElement).disabled).toBe(true)
  })
})
