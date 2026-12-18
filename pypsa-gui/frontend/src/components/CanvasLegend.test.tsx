// The one canvas legend (spec §5.1): the same fold, type rows and state rows in
// SLD, map and 3D; a state row only while that mark is drawn.
import { beforeEach, describe, expect, it } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import CanvasLegend, { StateRows, useLegendOpen } from './CanvasLegend'
import CanvasEmptyState from './CanvasEmptyState'
import { DEFAULT_VALUE_KEY } from './AssumedChip'
import { VIEWER_MUTATION_MESSAGE } from '../utils/viewerAccess'

beforeEach(() => { localStorage.clear() })

function Folding({ storageKey }: { storageKey: string }) {
  const [open, setOpen] = useLegendOpen(storageKey)
  return <CanvasLegend testId="x-legend" open={open} onOpenChange={setOpen} title="Buses · voltage"><p>rows</p></CanvasLegend>
}

describe('CanvasLegend', () => {
  it('folds to one "Legend" button and remembers the choice per key', async () => {
    const { unmount } = render(<Folding storageKey="k1" />)
    expect(screen.getByTestId('x-legend').textContent).toContain('Buses · voltage')
    await userEvent.click(screen.getByTestId('x-legend-toggle'))
    expect(screen.queryByTestId('x-legend')).toBeNull()
    expect(screen.getByTestId('x-legend-toggle').getAttribute('aria-expanded')).toBe('false')
    unmount()
    render(<Folding storageKey="k1" />)
    expect(screen.queryByTestId('x-legend')).toBeNull()
    render(<Folding storageKey="k2" />)
    expect(screen.getByTestId('x-legend')).toBeTruthy()
  })

  it('keys each drawn state in words, the triangle apart from the lens', () => {
    const { rerender } = render(<StateRows shown={{}} />)
    expect(document.body.textContent).toBe('')
    rerender(<StateRows shown={{ blocks: true, needsFor: 'Load flow', dimmedFor: 'Load flow' }} />)
    expect(screen.getByTestId('legend-state-blocks').textContent).toBe('Needs input (blocks a run)')
    expect(screen.getByTestId('legend-state-blocks').querySelector('[data-needs]')?.getAttribute('data-needs')).toBe('blocks')
    expect(screen.getByTestId('legend-state-needs').textContent).toBe('Needs input')
    expect(screen.getByTestId('legend-state-needs').querySelector('[data-needs]')?.getAttribute('data-needs')).toBe('lens')
    expect(screen.getByTestId('legend-state-dimmed').textContent).toBe('Not used by Load flow')
    expect(screen.queryByTestId('legend-state-assumed')).toBeNull()
  })

  it('keys the Assumed dot with the panel\'s Assumed chip and its one key sentence (exp-cat 04c)', () => {
    render(<StateRows shown={{ assumed: true }} />)
    const row = screen.getByTestId('legend-state-assumed')
    expect(row.textContent).toBe(`Assumed ${DEFAULT_VALUE_KEY}`)
    expect(row.querySelector('[data-assumed-dot]')).not.toBeNull()
    expect(row.querySelector('[data-state="assumed"]')).not.toBeNull()
  })
})

describe('CanvasEmptyState', () => {
  it('a read-only project (a viewer) gets the action disabled, its reason as the hint (pvr 07+08)', async () => {
    let clicked = 0
    render(<CanvasEmptyState title="No buses yet" actionTestId="add"
      action={{ label: 'Add a bus', onClick: () => { clicked += 1 }, disabledReason: VIEWER_MUTATION_MESSAGE }}>Add a bus.</CanvasEmptyState>)
    const button = screen.getByTestId('add')
    expect((button as HTMLButtonElement).disabled).toBe(true)
    expect(button.getAttribute('title')).toBe(VIEWER_MUTATION_MESSAGE)
    await userEvent.click(button)
    expect(clicked).toBe(0)
  })

  it('one status: what is missing, one sentence, one action', async () => {
    let clicked = 0
    render(<CanvasEmptyState title="No buses yet" action={{ label: 'Add a bus', onClick: () => { clicked += 1 } }}>
      Add a bus to start the network.</CanvasEmptyState>)
    expect(screen.getAllByRole('status')).toHaveLength(1)
    expect(screen.getByText('No buses yet')).toBeTruthy()
    expect(screen.getAllByRole('button')).toHaveLength(1)
    await userEvent.click(screen.getByRole('button', { name: 'Add a bus' }))
    expect(clicked).toBe(1)
  })
})
