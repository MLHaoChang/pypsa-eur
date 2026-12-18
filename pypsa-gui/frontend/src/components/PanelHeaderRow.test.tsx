import { readFileSync } from 'node:fs'
import { describe, expect, it, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import { PageHeader, PanelChromeContext, PanelHeaderRow } from './PageKit'

// One panel header (UI-COHESION-1 F3): FullPageTab's breadcrumb and PageHeader's compact row are the same row.
describe('PanelHeaderRow', () => {
  const row = (el: HTMLElement) => el.querySelector('header')!
  it('renders the same row from a PageHeader panel and from the breadcrumb', () => {
    const onClose = vi.fn()
    const a = render(
      <PanelChromeContext.Provider value={{ eyebrow: 'Scenarios & optimisation', onClose, claimHeader: () => {}, next: <button>Next: Readiness and run</button> }}>
        <PageHeader title="Solver settings" subtitle="Horizon and solver" />
      </PanelChromeContext.Provider>,
    )
    const ha = row(a.container)
    a.unmount()
    const b = render(
      <PanelHeaderRow eyebrow="Scenarios & optimisation" title="Solver settings" subtitle="Horizon and solver"
        next={<button>Next: Readiness and run</button>} onClose={onClose} />,
    )
    const hb = row(b.container)
    expect(ha.className).toBe(hb.className)
    expect(hb.querySelector('h1')!.className).toContain('text-h2')
    expect(hb.textContent).toContain('Next: Readiness and run')
    expect(screen.getByText('Close')).toBeTruthy()
  })
  it('never truncates the title', () => {
    const { container } = render(<PanelHeaderRow eyebrow="X" title="A very long panel title" onClose={() => {}} next={<button>Next</button>} />)
    expect(container.querySelector('h1')!.className).not.toContain('truncate')
    expect(container.querySelector('header')!.className).toContain('flex-wrap')
  })
  it('takes its background from the one --panel-header-bg token, set for light and dark', () => {
    const css = readFileSync('src/index.css', 'utf8')
    expect(css.match(/--panel-header-bg:/g)?.length).toBe(2)
    const { container } = render(<PanelHeaderRow eyebrow="X" title="T" onClose={() => {}} />)
    expect(container.querySelector('header')!.getAttribute('style')).toContain('var(--panel-header-bg)')
    expect(container.querySelector('header')!.getAttribute('style')).not.toContain('gradient')
  })
  it('drops the eyebrow and its slash when there is none', () => {
    const { container } = render(<PanelHeaderRow eyebrow="" title="Hub design" onClose={() => {}} />)
    expect(container.textContent).not.toContain('/')
  })
})
