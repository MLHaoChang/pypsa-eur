// UX 37 GO 2: one lens per workbench. The canvas chip reads and clears the
// panel's own store (usePanelView), so a Clear anywhere clears it everywhere.
import { afterEach, describe, expect, it } from 'vitest'
import { act, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import CanvasLensChip from './CanvasLensChip'
import { usePanelView } from '../catalogue/panelStore'

afterEach(() => { act(() => usePanelView.getState().setLens('all')) })

const chip = () => render(<QueryClientProvider client={new QueryClient()}><CanvasLensChip /></QueryClientProvider>)

describe('CanvasLensChip', () => {
  it('shows only while the panel lens is set, and its Clear clears the panel lens', async () => {
    chip()
    expect(screen.queryByTestId('canvas-lens-chip')).toBeNull()
    act(() => usePanelView.getState().setLens('adequacy'))
    expect(screen.getByTestId('canvas-lens-chip').textContent).toContain('Showing for:')
    await userEvent.click(screen.getByTestId('canvas-lens-clear'))
    expect(usePanelView.getState().lens).toBe('all')
    expect(screen.queryByTestId('canvas-lens-chip')).toBeNull()
  })
  it('a lens cleared in the panel removes the canvas chip', () => {
    chip()
    act(() => usePanelView.getState().setLens('load_flow'))
    expect(screen.getByTestId('canvas-lens-chip')).toBeTruthy()
    act(() => usePanelView.getState().setLens('all'))
    expect(screen.queryByTestId('canvas-lens-chip')).toBeNull()
  })
})
