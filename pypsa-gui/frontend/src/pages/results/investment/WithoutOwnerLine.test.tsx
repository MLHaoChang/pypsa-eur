import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { useUIStore } from '../../../store/uiStore'
import { Headlines } from './InvestmentCaseView'
import WithoutOwnerLine from './WithoutOwnerLine'
import { withoutOwnerWords } from './financeModel'

const FLAGS = ['built_without_owner:scgt_new:EUR:11627898']
const scrolled: string[] = []

beforeEach(() => {
  vi.useFakeTimers()
  scrolled.length = 0
  Element.prototype.scrollIntoView = function (this: Element) { scrolled.push(this.id || this.getAttribute('data-testid') || '') }
  useUIStore.setState({ flowReturn: null, economicsTabRequest: null, activeSlidePanel: 'results' })
})
afterEach(() => { cleanup(); vi.useRealTimers(); document.body.innerHTML = '' })

/** Section 7's Parties block as the shell draws it, its editors folded and still loading. */
function partiesBlock() {
  const block = document.createElement('section')
  block.dataset.testid = 'commercial-block-parties'
  block.innerHTML = '<details data-testid="commercial-edit-parties"></details>'
  document.body.append(block)
  return block.querySelector('details')!
}
const loaded = (into: Element) => { into.innerHTML = '<h4 id="vf-d-assets">Asset owners</h4>' }

describe('a built asset without an owner, and the way to set one (DC study chain 61)', () => {
  it('stands beside the headlines with its link', () => {
    const report = { sections: { project: { status: 'ok', payload: { flags: FLAGS } } }, completeness: {} }
    render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <Headlines report={report as never} /></QueryClientProvider>)
    expect(screen.getByTestId('ic-without-owner').textContent).toBe(`${withoutOwnerWords(FLAGS)} Asset owners ›`)
  })

  it('draws nothing when every built asset has an owner', () => {
    const { container } = render(<WithoutOwnerLine flags={['not_built:pv']} section="case" testId="line" />)
    expect(container.innerHTML).toBe('')
  })

  it('unfolds the Parties editors in Guided and goes to the owners once they have loaded', () => {
    useUIStore.setState({ uiMode: 'guided' })
    const edit = partiesBlock()
    render(<WithoutOwnerLine flags={FLAGS} section="case" testId="line" />)
    fireEvent.click(screen.getByTestId('line-link'))
    act(() => { vi.advanceTimersByTime(250) })
    expect(useUIStore.getState().activeSection).toBe('commercial')
    expect(edit.open).toBe(true)
    expect(scrolled).toEqual(['commercial-block-parties'])
    loaded(edit)
    act(() => { vi.advanceTimersByTime(1000) })
    expect(scrolled).toEqual(['commercial-block-parties', 'vf-d-assets'])   // once: the page is the user's after that
  })

  it('opens the Parties tab in Expert at the owners, and Back shows the Investment section again', () => {
    useUIStore.setState({ uiMode: 'expert' })
    loaded(document.body.appendChild(document.createElement('div')))
    render(<WithoutOwnerLine flags={FLAGS} section="business_case" testId="line" />)
    fireEvent.click(screen.getByTestId('line-link'))
    expect(useUIStore.getState().economicsTabRequest).toBe('parties')
    act(() => { vi.advanceTimersByTime(10) })
    expect(scrolled).toEqual(['vf-d-assets'])
    expect(useUIStore.getState().flowReturn).toMatchObject({
      label: 'Investment', resultsBack: { tab: 'investment', section: 'business_case' } })
  })

  it('stops looking when the owners never load', () => {
    useUIStore.setState({ uiMode: 'guided' })
    render(<WithoutOwnerLine flags={FLAGS} section="case" testId="line" />)
    fireEvent.click(screen.getByTestId('line-link'))
    act(() => { vi.advanceTimersByTime(10_000) })
    expect(vi.getTimerCount()).toBe(0)
    expect(scrolled).toEqual([])
  })
})
