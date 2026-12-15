// DC 14 S4: the create form's "Campus layout (optional)" section, in Guided and
// Expert alike (one body), and the large-campus hint (UX (49) S4).
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { DcLoadForm } from './DcLoadForm'
import { useUIStore } from '../../../store/uiStore'

afterEach(cleanup)
beforeEach(() => useUIStore.setState({ uiMode: 'guided' }))

const open = () => {
  const d = screen.getByTestId('dc-form-layout-section') as HTMLDetailsElement
  d.open = true
  fireEvent(d, new Event('toggle'))
}
const mount = (templateId = 'eh_datacenter') => {
  const mutate = vi.fn()
  render(<DcLoadForm templateId={templateId} templateName="Data Center Energy Hub"
    create={{ mutate, isPending: false }} disabledReason={null} onCancel={() => {}} />)
  return mutate
}
const posted = (mutate: ReturnType<typeof vi.fn>) => mutate.mock.calls[0][0].params

describe('Campus layout section', () => {
  it('is off by default and posts no layout', async () => {
    const mutate = mount()
    expect(screen.getByText('▸ Campus layout (optional)')).toBeTruthy()
    await userEvent.click(screen.getByTestId('dc-form-create'))
    expect(posted(mutate)).toEqual({ dc_load: {} })
  })

  it('on with N blank: the suggestion as placeholder, the reason as hint, sized at create; posts {}', async () => {
    const mutate = mount()
    open()
    await userEvent.click(screen.getByTestId('dc-form-layout'))
    const du = screen.getByLabelText('Deployment units (DU)') as HTMLInputElement
    expect(du.placeholder).toBe('5')
    expect(screen.getByTestId('dc-form-layout-hint').textContent).toBe(
      'Suggested: 5, from 2 × 4 MVA of compute transformers per unit. Left blank, it is derived at create.')
    expect(screen.getAllByText('sized at create')).toHaveLength(6)
    await userEvent.click(screen.getByTestId('dc-form-create'))
    expect(posted(mutate)).toEqual({ dc_load: { layout: {} } })
  })

  it('on with N typed: the hint stays, and N is posted', async () => {
    const mutate = mount()
    open()
    await userEvent.click(screen.getByTestId('dc-form-layout'))
    await userEvent.type(screen.getByLabelText('Deployment units (DU)'), '8')
    expect(screen.getByTestId('dc-form-layout-hint').textContent).toBe('Suggested: 5, from 2 × 4 MVA of compute transformers per unit.')
    await userEvent.click(screen.getByTestId('dc-form-create'))
    expect(posted(mutate)).toEqual({ dc_load: { layout: { du_count: 8 } } })
  })

  it('a bad N is named beside the field and blocks Create', async () => {
    const mutate = mount()
    open()
    await userEvent.click(screen.getByTestId('dc-form-layout'))
    await userEvent.type(screen.getByLabelText('Deployment units (DU)'), '0')
    expect(screen.getByTestId('dc-form-error-layout').textContent).toBe('Deployment units (DU): enter a whole number from 1 to 99, or leave it blank.')
    expect(screen.getByTestId('dc-form-create').hasAttribute('disabled')).toBe(true)
    expect(mutate).not.toHaveBeenCalled()
  })

  it('Guided shows Class · Transformers · MVA; Expert adds LV kV and Impedance (%Z)', async () => {
    mount()
    open()
    await userEvent.click(screen.getByTestId('dc-form-layout'))
    const heads = () => Array.from(screen.getByTestId('dc-form-layout-classes').querySelectorAll('th')).map(t => t.textContent)
    expect(heads()).toEqual(['Class', 'Transformers', 'MVA'])
    cleanup()
    useUIStore.setState({ uiMode: 'expert' })
    mount()
    open()
    await userEvent.click(screen.getByTestId('dc-form-layout'))
    expect(heads()).toEqual(['Class', 'Transformers', 'MVA', 'LV kV', 'Impedance (%Z)'])
    expect(screen.getByTestId('dc-form-layout-row-compute').textContent).toBe('Computesized at create40.486')
    expect(screen.getByTestId('dc-form-layout-row-core-support').textContent).toBe('Support (core unit)sized at create20.4156')
  })

  it('Guided and Expert post the same body', async () => {
    const bodies = []
    for (const mode of ['guided', 'expert'] as const) {
      useUIStore.setState({ uiMode: mode })
      const mutate = mount('eh_datacenter_staged')
      open()
      await userEvent.click(screen.getByTestId('dc-form-layout'))
      await userEvent.type(screen.getByLabelText('Deployment units (DU)'), '6')
      await userEvent.click(screen.getByTestId('dc-form-create'))
      bodies.push(posted(mutate))
      cleanup()
    }
    expect(bodies[0]).toEqual(bodies[1])
    expect(bodies[0]).toEqual({ dc_load: { layout: { du_count: 6 } } })
  })
})

describe('large-campus hint', () => {
  it('points to the section at 20 MW and above, while the layout is off', async () => {
    mount()
    expect(screen.getByTestId('dc-form-large-campus').textContent).toBe(
      'Large campus: you can model it as deployment units under Campus layout below.')
    const it = screen.getByTestId('dc-form-it')
    await userEvent.clear(it)
    await userEvent.type(it, '19.9')
    expect(screen.queryByTestId('dc-form-large-campus')).toBeNull()
    await userEvent.clear(it)
    await userEvent.type(it, '20')
    expect(screen.getByTestId('dc-form-large-campus')).toBeTruthy()
    open()
    await userEvent.click(screen.getByTestId('dc-form-layout'))
    expect(screen.queryByTestId('dc-form-large-campus')).toBeNull()
  })
})
