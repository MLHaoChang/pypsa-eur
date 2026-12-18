// What the map tells a user whose buses have no coordinates. This replaced a
// transient toast that fired once and vanished — see D5 in
// docs/superpowers/specs/2026-07-30-unplaced-buses-map-design.md. A message
// that disappears is most of why the original bug went unreported for so long.
import { describe, it, expect, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import UnplacedBusesPanel from './UnplacedBusesPanel'

const noop = () => {}

describe('UnplacedBusesPanel', () => {
  it('renders nothing when every bus is placed', () => {
    const { container } = render(
      <UnplacedBusesPanel unplacedCount={0} totalCount={12} placing={false} onStartPlacing={noop} />,
    )
    expect(container.firstChild).toBeNull()
  })

  it('explains the problem in full when no bus is placed', () => {
    render(
      <UnplacedBusesPanel unplacedCount={3} totalCount={3} placing={false} onStartPlacing={noop} />,
    )
    expect(screen.getByText(/no bus has a location yet/i)).toBeDefined()
    // The count has to be on screen: "3 buses" tells the user it is their
    // whole network. The copy must be true of every bus the predicate
    // rejects — NaN, null and out-of-range coordinates, not just the exact
    // (0, 0) default — so it says "no usable location" rather than claiming
    // every bus is AT 0, 0. "0, 0" stays as the common-case explanation
    // without over-claiming it's the only one.
    expect(screen.getByText(/all 3 buses/i)).toBeDefined()
    expect(screen.getByText(/no usable location/i)).toBeDefined()
    expect(screen.getByText(/0, 0/)).toBeDefined()
  })

  it('shrinks to a count when only some buses are unplaced', () => {
    render(
      <UnplacedBusesPanel unplacedCount={3} totalCount={12} placing={false} onStartPlacing={noop} />,
    )
    expect(screen.getByText(/3 of 12 buses unplaced/i)).toBeDefined()
    expect(screen.queryByText(/no bus has a location yet/i)).toBeNull()
  })

  it('starts placement when the action is pressed', async () => {
    const onStartPlacing = vi.fn()
    render(
      <UnplacedBusesPanel unplacedCount={3} totalCount={3} placing={false} onStartPlacing={onStartPlacing} />,
    )
    await userEvent.click(screen.getByRole('button', { name: /place buses on the map/i }))
    expect(onStartPlacing).toHaveBeenCalledTimes(1)
  })

  it('gets out of the way while placement is running', () => {
    // The panel sits over the map. Leaving it up during placement would cover
    // the very thing the user has to click.
    const { container } = render(
      <UnplacedBusesPanel unplacedCount={3} totalCount={3} placing onStartPlacing={noop} />,
    )
    expect(container.firstChild).toBeNull()
  })

  it('offers "place all around this point" with the campus prompt when the caller provides it (M4)', async () => {
    const onStartPlacingAll = vi.fn(), onStartPlacing = vi.fn()
    render(
      <UnplacedBusesPanel unplacedCount={3} totalCount={3} placing={false} onStartPlacing={onStartPlacing} onStartPlacingAll={onStartPlacingAll} />,
    )
    expect(screen.getByText(/place your campus: pick the grid connection on the map/i)).toBeDefined()
    await userEvent.click(screen.getByRole('button', { name: /place all buses around this point/i }))
    expect(onStartPlacingAll).toHaveBeenCalledTimes(1)
    expect(screen.getAllByRole('button')).toHaveLength(1)
  })

  it('without the place-all action the prompt and button are absent', () => {
    render(<UnplacedBusesPanel unplacedCount={3} totalCount={3} placing={false} onStartPlacing={noop} />)
    expect(screen.queryByText(/place your campus/i)).toBeNull()
    expect(screen.queryByRole('button', { name: /around this point/i })).toBeNull()
  })

  it('place case: one status region, one action, one sentence of reason (UI-COHESION-1)', async () => {
    const onStartPlacing = vi.fn()
    render(<UnplacedBusesPanel unplacedCount={3} totalCount={3} placing={false} onStartPlacing={onStartPlacing} />)
    expect(screen.getAllByRole('status')).toHaveLength(1)
    expect(screen.getByText('No bus has a location yet')).toBeDefined()
    expect(screen.getAllByRole('button')).toHaveLength(1)
    expect(screen.getByText(/paste a lat, lng pair/i)).toBeDefined()
    await userEvent.click(screen.getByRole('button', { name: /place buses on the map/i }))
    expect(onStartPlacing).toHaveBeenCalledTimes(1)
  })
})
