// A results reader's 204 says why there are no figures: with `X-Results-State: out_of_date` the inputs changed
// after the last run; without it nothing has run. The shared empty states say each in one way.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import NotSolved from './NotSolved'
import ResultsOutOfDate, {
  OUT_OF_DATE_FIGURES_REASON, OUT_OF_DATE_FIGURES_TEXT, OUT_OF_DATE_REASON, OUT_OF_DATE_TEXT, useOutOfDateReasons,
} from '../../components/ResultsOutOfDate'
import { renderHook } from '@testing-library/react'
import { useOutOfDateFiguresServed, useResultsOutOfDate } from '../../hooks/useResultsOutOfDate'
import { noteResultsResponse, OUT_OF_DATE_EXPORT_LINE, RULES_CHANGED_EXPORT_LINE, useResultsOutOfDateFlag } from '../../store/resultsOutOfDate'
import { useUIStore } from '../../store/uiStore'

const kinds = vi.hoisted(() => ({ stale: ['Optimisation'] as string[] }))
vi.mock('../../hooks/useStaleRunKinds', () => ({ useStaleRunKinds: () => kinds.stale }))
const rules = vi.hoisted(() => ({ only: false }))
vi.mock('../../hooks/useOnlyRulesChanged', () => ({ useOnlyRulesChanged: () => rules.only }))
const projectRun = vi.hoisted(() => ({ busy: null as object | null }))
vi.mock('../../hooks/useProjectRun', () => ({ useProjectRun: () => projectRun.busy }))
vi.mock('../../hooks/useSiteLocationGate', () => ({ SITE_LOCATION_CODE: 'site_location_missing', useSiteLocationGate: () => ({ missing: false, message: null }) }))

const hdr = (v?: string) => ({ get: (k: string) => (k.toLowerCase() === 'x-results-state' ? v : undefined) })

beforeEach(() => {
  kinds.stale = ['Optimisation']
  projectRun.busy = null
  rules.only = false
  useResultsOutOfDateFlag.setState({ project: null, served: false })
  useUIStore.setState({ uiMode: 'expert', currentProject: 'A' } as never)
})
afterEach(cleanup)

describe('results 204 states', () => {
  it('204 with the header: the out-of-date sentence and the Run control', () => {
    const run = vi.fn()
    useUIStore.setState({ requestDispatchSolve: run } as never)
    noteResultsResponse('/results/generators', 204, hdr('out_of_date'))
    render(<NotSolved what="Dispatch" />)
    expect(screen.getByTestId('results-out-of-date').textContent).toContain(
      'Out of date: the inputs changed after the last run. Run again to see the figures.')
    expect(OUT_OF_DATE_TEXT).toBe('Out of date: the inputs changed after the last run. Run again to see the figures.')
    expect(screen.queryByText('Not run yet')).toBeNull()
    const buttons = screen.getAllByRole('button')
    expect(buttons).toHaveLength(1)
    fireEvent.click(buttons[0])
    expect(run).toHaveBeenCalledOnce()
  })
  it('a run that only a corrected solve rule made out of date never blames an edit', () => {
    rules.only = true
    const { unmount } = render(<ResultsOutOfDate figures />)
    expect(screen.getByRole('status').textContent).toContain('Out of date: the app now solves this project more '
      + 'accurately. These figures are from the last run. Run again to update them.')
    unmount()
    render(<ResultsOutOfDate />)
    expect(screen.getByRole('status').textContent).toContain(
      'Out of date: the app now solves this project more accurately. Run again to see the figures.')
  })
  it('the reason beside a pill follows the same rule', () => {
    const Reasons = () => { const why = useOutOfDateReasons(); return <p>{why.reason}|{why.figures}</p> }
    const { container, rerender } = render(<Reasons />)
    expect(container.textContent).toBe(`${OUT_OF_DATE_REASON}|${OUT_OF_DATE_FIGURES_REASON}`)
    rules.only = true
    rerender(<Reasons />)
    expect(container.textContent).toBe('The app now solves this project more accurately. Run again to see the figures.'
      + '|The app now solves this project more accurately. These figures are from the last run. Run again to update them.')
  })
  it("names each mode's own run (template-e2e 18): Guided never says solve", () => {
    noteResultsResponse('/results/generators', 204, hdr('out_of_date'))
    render(<NotSolved what="Dispatch" />)
    expect(screen.getByRole('button').textContent).toBe('Run the solve')
    cleanup()
    useUIStore.setState({ uiMode: 'guided' } as never)
    render(<NotSolved what="Dispatch" />)
    expect(screen.getByRole('button').textContent).toBe('Run the optimisation')
  })
  it('offers no second run while one is queued or going', () => {
    projectRun.busy = { name: 'Optimisation', stage: 'Solving', steps: '', startedAt: 0, jobId: 'j', queued: false }
    noteResultsResponse('/results/generators', 204, hdr('out_of_date'))
    render(<NotSolved what="Dispatch" />)
    expect((screen.getByRole('button') as HTMLButtonElement).disabled).toBe(true)
  })
  it('204 without the header: the old Not run yet state', () => {
    noteResultsResponse('/results/generators', 204, hdr('out_of_date'))
    noteResultsResponse('/results/generators', 204, hdr(undefined))
    render(<NotSolved what="Dispatch" />)
    expect(screen.getByText('Not run yet')).toBeTruthy()
    expect(screen.queryByText(/Out of date/)).toBeNull()
  })
  it('a 200, or a 204 outside /results, leaves the flag alone', () => {
    noteResultsResponse('/results/generators', 204, hdr('out_of_date'))
    noteResultsResponse('/results/lines', 200, hdr(undefined))
    noteResultsResponse('/network/foo', 204, hdr(undefined))
    expect(useResultsOutOfDateFlag.getState().project).toBe('A')
  })
  it('another project, or a flow that no longer reads out of date, never shows the sentence', () => {
    noteResultsResponse('/results/generators', 204, hdr('out_of_date'))
    useUIStore.setState({ currentProject: 'B' } as never)
    const { unmount } = render(<NotSolved what="Dispatch" />)
    expect(screen.getByText('Not run yet')).toBeTruthy()
    expect(screen.queryByTestId('results-out-of-date')).toBeNull()
    unmount()
    useUIStore.setState({ currentProject: 'A' } as never)
    kinds.stale = []
    render(<NotSolved what="Dispatch" />)
    expect(screen.getByText('Not run yet')).toBeTruthy()
  })
})

// Provenance-graph 14: the readers serve the last run's own figures (200 with the header).
describe('results served out of date', () => {
  const served = () => renderHook(() => [useResultsOutOfDate(), useOutOfDateFiguresServed()]).result.current
  it('a 200 with the header marks the figures served out of date', () => {
    noteResultsResponse('/results/generators', 200, hdr('out_of_date'))
    expect(served()).toEqual([true, true])
  })
  it('a 204 with the header withholds: out of date, nothing served', () => {
    noteResultsResponse('/results/generators', 204, hdr('out_of_date'))
    expect(served()).toEqual([true, false])
  })
  it('a sibling reader that withholds does not take the band from served figures', () => {
    noteResultsResponse('/results/generators', 200, hdr('out_of_date'))
    noteResultsResponse('/results/billing', 204, hdr('out_of_date'))
    expect(served()).toEqual([true, true])
  })
  it('a re-run (the flow fresh again) ends it', () => {
    noteResultsResponse('/results/generators', 200, hdr('out_of_date'))
    kinds.stale = []
    expect(served()).toEqual([false, false])
  })
  it('a plain 204 from a never-run investment case or study keeps the band on served figures', () => {
    noteResultsResponse('/results/billing', 200, hdr('out_of_date'))
    noteResultsResponse('/results/investment_case', 204, hdr(undefined))
    noteResultsResponse('/results/eh_study', 204, hdr(undefined))
    expect(served()).toEqual([true, true])
  })
  it('the band says the figures are the last run\'s and offers the run', () => {
    const run = vi.fn()
    useUIStore.setState({ requestDispatchSolve: run } as never)
    render(<ResultsOutOfDate figures />)
    expect(screen.getByTestId('results-out-of-date-band').textContent).toContain(OUT_OF_DATE_FIGURES_TEXT)
    fireEvent.click(screen.getByRole('button', { name: 'Run the solve' }))
    expect(run).toHaveBeenCalledOnce()
  })
})

// A corrected solve rule: the user edited nothing, so the readers send no header and the flow alone says it.
describe('out of date because the app now solves the project otherwise', () => {
  beforeEach(() => { rules.only = true })
  const servedNow = () => renderHook(() => [useResultsOutOfDate(), useOutOfDateFiguresServed()]).result.current
  it('the band stands over the kept figures without any header, and not over withheld ones', () => {
    expect(servedNow()).toEqual([false, true])
    noteResultsResponse('/results/generators', 204, hdr('out_of_date'))
    expect(servedNow()).toEqual([true, false])
  })
  it('a CSV export says so in its first line', async () => {
    const { downloadCSV } = await import('./shared')
    let blob: Blob | null = null
    const create = vi.spyOn(URL, 'createObjectURL').mockImplementation((b: Blob | MediaSource) => { blob = b as Blob; return 'blob:x' })
    const revoke = vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => {})
    const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {})
    const hook = renderHook(() => useResultsOutOfDate())
    downloadCSV('gen.csv', ['a'], [[1]])
    expect(await blob!.text()).toBe(`${RULES_CHANGED_EXPORT_LINE}\r\na\r\n1\r\n`)
    rules.only = false
    kinds.stale = []
    hook.rerender()
    downloadCSV('gen.csv', ['a'], [[1]])
    expect(await blob!.text()).toBe('a\r\n1\r\n')
    for (const m of [create, revoke, click]) m.mockRestore()
  })
})

describe('CSV exports of out-of-date figures (UX 42)', () => {
  it('say "Out of date" in their first line and name, only while the served figures are stale', async () => {
    const { downloadCSV } = await import('./shared')
    const { csvExportMark } = await import('../../store/resultsOutOfDate')
    const files: { name: string; text: Promise<string> }[] = []
    let blob: Blob | null = null
    const create = vi.spyOn(URL, 'createObjectURL').mockImplementation((b: Blob | MediaSource) => { blob = b as Blob; return 'blob:x' })
    const revoke = vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => {})
    const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) {
      files.push({ name: this.download, text: blob!.text() })
    })
    noteResultsResponse('/results/generators', 200, hdr('out_of_date'))
    const first = renderHook(() => useResultsOutOfDate())
    expect(csvExportMark.outOfDate).toBe(true)
    downloadCSV('gen.csv', ['a'], [[1]])
    expect(files[0].name).toBe('gen_out_of_date.csv')
    expect(OUT_OF_DATE_EXPORT_LINE.startsWith('# ')).toBe(true) // a comment line readers skip (UX 42)
    expect(await files[0].text).toBe(`${OUT_OF_DATE_EXPORT_LINE}\r\na\r\n1\r\n`)
    kinds.stale = []
    first.rerender()
    expect(csvExportMark.outOfDate).toBe(false)
    downloadCSV('gen.csv', ['a'], [[1]])
    expect(files[1].name).toBe('gen.csv')
    expect(await files[1].text).toBe('a\r\n1\r\n')
    for (const m of [create, revoke, click]) m.mockRestore()
  })
})

describe('downloaded chart pictures of out-of-date figures (E8-43)', () => {
  const chart = (inner = '') => {
    const host = document.createElement('div')
    host.innerHTML = `<svg xmlns="http://www.w3.org/2000/svg" width="400" height="200"${inner}><g/></svg>`
    const svg = host.querySelector('svg')!
    svg.getBoundingClientRect = () => ({ width: 400, height: 200 }) as DOMRect
    return host
  }
  const saved = async (host: HTMLElement) => {
    const { downloadSVG } = await import('./shared')
    let blob: Blob | null = null, name = ''
    const create = vi.spyOn(URL, 'createObjectURL').mockImplementation((b: Blob | MediaSource) => { blob = b as Blob; return 'blob:x' })
    const revoke = vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => {})
    const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) { name = this.download })
    expect(downloadSVG(host, 'gen.svg')).toBe(true)
    const text = await blob!.text()
    for (const m of [create, revoke, click]) m.mockRestore()
    return { name, svg: new DOMParser().parseFromString(text, 'image/svg+xml').documentElement }
  }

  it('say so under the chart and in the name, and nothing while current', async () => {
    const { csvExportMark, OUT_OF_DATE_EXPORT_LINE: line, RULES_CHANGED_EXPORT_LINE } = await import('../../store/resultsOutOfDate')
    try {
      csvExportMark.outOfDate = false
      const current = await saved(chart())
      expect(current.name).toBe('gen.svg')
      expect(current.svg.getAttribute('height')).toBe('200')
      expect(current.svg.textContent).toBe('')

      csvExportMark.outOfDate = true
      const host = chart(' viewBox="0 0 800 400"')
      const old = await saved(host)
      expect(old.name).toBe('gen_out_of_date.svg')
      expect(old.svg.textContent).toBe(line.slice(2))
      // The chart keeps its scale: 20 px more picture, 40 more units at two units a pixel.
      expect(old.svg.getAttribute('height')).toBe('220')
      expect(old.svg.getAttribute('viewBox')).toBe('0 0 800 440')
      expect(host.textContent).toBe('') // the chart on the page is not touched

      csvExportMark.rulesOnly = true
      expect((await saved(chart())).svg.textContent).toBe(RULES_CHANGED_EXPORT_LINE.slice(2))
    } finally { csvExportMark.outOfDate = csvExportMark.rulesOnly = false }
  })
})
