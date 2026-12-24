import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import NotSolved, { isNotSolvedRefusal, NotSolvedRefusal } from './NotSolved'
import { useUIStore } from '../../store/uiStore'

const flow = vi.hoisted(() => ({ hasStudy: true, stale: [] as string[], noLocation: false }))
const MESSAGE = 'The site has no location: set its latitude and longitude before running.'
vi.mock('../../hooks/useSiteLocationGate', () => ({
  SITE_LOCATION_CODE: 'site_location_missing',
  useSiteLocationGate: () => ({ missing: flow.noLocation, message: flow.noLocation ? MESSAGE : null }),
}))
vi.mock('../../layout/flowNavigation', () => ({ openSiteAnchor: vi.fn() }))
vi.mock('../../hooks/useVerdictStudyEntry', () => ({ useVerdictStudyEntry: () => ({ hasStudy: flow.hasStudy }) }))
vi.mock('../../hooks/useStaleRunKinds', () => ({ useStaleRunKinds: () => flow.stale }))
vi.mock('../../hooks/useOnlyRulesChanged', () => ({ useOnlyRulesChanged: () => false }))

// The out-of-date state has its own test (resultsOutOfDate.test.tsx); here the run has not gone out of date.
vi.mock('../../hooks/useResultsOutOfDate', () => ({ useResultsOutOfDate: () => false }))

afterEach(() => { cleanup(); flow.noLocation = false })

describe('NotSolved — a result tab before the solve (UX template audit H2)', () => {
  it('says what is missing and why, with no header instructions', () => {
    render(<NotSolved what="Dispatch" />)
    expect(screen.getByText('Not run yet')).toBeTruthy()
    expect(screen.getByText(/Dispatch comes from the hour-by-hour solve/)).toBeTruthy()
    expect(document.body.textContent).not.toMatch(/header/i)
  })

  it('runs the solve from right here', () => {
    const before = useUIStore.getState().runSolveRequest
    render(<NotSolved what="Prices" />)
    fireEvent.click(screen.getByRole('button', { name: 'Run the solve' }))
    expect(useUIStore.getState().runSolveRequest).toBe(before + 1)
  })

  it('an unlocated project: the run is disabled, the shared reason shows, and its link opens the site coordinates', async () => {
    flow.noLocation = true
    const before = useUIStore.getState().runSolveRequest
    render(<NotSolved what="Prices" />)
    const run = screen.getByRole('button', { name: 'Run the solve' }) as HTMLButtonElement
    expect(run.disabled).toBe(true)
    fireEvent.click(run)
    expect(useUIStore.getState().runSolveRequest).toBe(before)
    expect(screen.getByText(MESSAGE)).toBeTruthy()
    const { openSiteAnchor } = await import('../../layout/flowNavigation')
    fireEvent.click(screen.getByRole('button', { name: /Set latitude and longitude/ }))
    expect(openSiteAnchor).toHaveBeenCalled()
  })

  it('warns in Guided, and only there, that solving makes a finished study out of date (UX review N4)', () => {
    useUIStore.setState({ uiMode: 'guided' })
    const { unmount } = render(<NotSolved what="Dispatch" />)
    expect(screen.getByText(/solving makes its results out of date/)).toBeTruthy()
    unmount()
    useUIStore.setState({ uiMode: 'expert' })
    render(<NotSolved what="Dispatch" />)
    expect(document.body.textContent).not.toMatch(/out of date/)
  })
})

// DC coherence 04 (UX plan GO, points 1-3): which sentence covers which state.
//   no run they can read          -> "Not run yet": the cause, then which run they read
//   study ran, network edited since -> "Out of date": never "has not run yet"
// The button names the run it starts: the study in Guided on a project with one, else the solve.
describe('NotSolvedRefusal — the grid checks before a run they can read (C#04)', () => {
  afterEach(() => { flow.hasStudy = true; flow.stale = [] })

  it('not run: cause first, then which run they read, in two short sentences; Guided runs the study', () => {
    useUIStore.setState({ uiMode: 'guided' })
    render(<NotSolvedRefusal what="The grid checks" />)
    expect(screen.getByText('Not run yet')).toBeTruthy()
    expect(document.body.textContent).toContain(
      'The grid checks come from the hour-by-hour solve of the whole network, which has not run yet. '
      + "They read the latest run: the study's, or the project's own solve once the network is edited after the study.")
    expect(document.body.textContent).not.toMatch(/Run it/)
    const before = useUIStore.getState().runSolveRequest
    fireEvent.click(screen.getByRole('button', { name: 'Run the study' }))
    expect(useUIStore.getState().runSolveRequest).toBe(before + 1)
    expect(useUIStore.getState().runSolveProject).toBe(true)
  })

  it('Expert, and Guided with no study, names the solve', () => {
    useUIStore.setState({ uiMode: 'expert' })
    const { unmount } = render(<NotSolvedRefusal what="The grid checks" />)
    expect(screen.getByRole('button', { name: 'Run the solve' })).toBeTruthy()
    unmount()
    useUIStore.setState({ uiMode: 'guided' }); flow.hasStudy = false
    render(<NotSolvedRefusal what="The grid checks" />)
    expect(screen.getByRole('button', { name: 'Run the solve' })).toBeTruthy()
  })

  it('a study edited after it ran is out of date, never "has not run yet"', () => {
    useUIStore.setState({ uiMode: 'guided' }); flow.stale = ['Study']
    render(<NotSolvedRefusal what="The grid checks" />)
    expect(screen.getByText('Out of date')).toBeTruthy()
    expect(document.body.textContent).toContain(
      'The network was edited after the study ran, so the grid checks cannot read its run. Run the study again to update them.')
    expect(document.body.textContent).not.toMatch(/has not run yet/)
    expect(screen.getByRole('button', { name: 'Run the study' })).toBeTruthy()
  })

  it("a study solve that cannot be read says so in the server's words, with the run as its action", () => {
    useUIStore.setState({ uiMode: 'guided' })
    const text = "the grid checks read the study's solve, but the saved study solve is another run's; "
      + 'run the study again, or run the solve'
    expect(isNotSolvedRefusal(text)).toBe(true)
    render(<NotSolvedRefusal what="The grid checks" refusal={text} />)
    expect(document.body.textContent).toContain(
      "The grid checks read the study's solve, but the saved study solve is another run's.")
    expect(document.body.textContent).not.toMatch(/has not run yet|run the study again/)
    expect(screen.getByRole('button', { name: 'Run the study' })).toBeTruthy()
  })
})
