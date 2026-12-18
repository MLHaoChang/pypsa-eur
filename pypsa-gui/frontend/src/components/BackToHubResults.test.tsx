import { afterEach, describe, expect, it } from 'vitest'
import { cleanup, render, screen } from '@testing-library/react'
import BackToHubResults from './BackToHubResults'
import { useUIStore } from '../store/uiStore'

afterEach(() => { cleanup(); useUIStore.setState({ flowReturn: null }) })

describe('BackToHubResults (reports issue 17)', () => {
  it('shows the in-page Back to the hub design when no floating Back pill is showing', () => {
    useUIStore.setState({ flowReturn: null })
    render(<BackToHubResults />)
    expect(screen.getByTestId('results-back-to-hub')).toBeTruthy()
  })

  it('shows nothing while the floating "Back to <origin>" pill is up, so there is one Back', () => {
    useUIStore.setState({ flowReturn: { label: 'Results & reports' } as never })
    render(<BackToHubResults />)
    expect(screen.queryByTestId('results-back-to-hub')).toBeNull()
  })
})
