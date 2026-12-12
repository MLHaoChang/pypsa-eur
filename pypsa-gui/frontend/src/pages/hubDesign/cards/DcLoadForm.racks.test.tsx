// DC 05b: the hall / PDU / rack breakdown row beside the IT load, and its create body.
import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { DcLoadForm } from './DcLoadForm'
import { dcLoadBody, initialDcDraft, validateDc } from '../dcLoadForm'

afterEach(cleanup)
const open = () => {
  const d = screen.getByTestId('dc-form-racks') as HTMLDetailsElement
  d.open = true
  fireEvent(d, new Event('toggle'))
}
const mount = (templateId: string) => render(<DcLoadForm templateId={templateId} templateName="Data Center Energy Hub"
  create={{ mutate: vi.fn(), isPending: false }} disabledReason={null} onCancel={() => {}} />)

describe('rack breakdown row', () => {
  it('single-year: shows the MW the racks give and a mismatch note beyond 10 %', async () => {
    mount('eh_datacenter')
    const user = userEvent.setup()
    open()
    for (const [k, v] of [['halls', '3'], ['pdus', '10'], ['racks', '12'], ['kw', '100']]) {
      await user.type(screen.getByTestId(`dc-form-racks-${k}-0`), v)
    }
    expect(screen.getByTestId('dc-form-racks-derived-0').textContent).toBe('36.0 MW IT · typed 36.0 MW IT (typed wins)')
    expect(screen.queryByTestId('dc-form-racks-mismatch-0')).toBeNull()
    await user.type(screen.getByTestId('dc-form-racks-halls-0'), '0')
    expect(screen.getByTestId('dc-form-racks-mismatch-0').textContent).toMatch(/The typed IT load is 36\.0 MW/)
  })
  it('staged: one row per phase, "planned"', () => {
    mount('eh_datacenter_staged')
    open()
    expect(screen.getByTestId('dc-form-racks-phase-2')).toBeTruthy()
    expect(screen.getByText(/never replaces the planned IT load/)).toBeTruthy()
  })
})

describe('rack breakdown draft', () => {
  it('an unused draft adds nothing to the body', () => {
    expect(dcLoadBody(initialDcDraft(), 'eh_datacenter')).toEqual({ dc_load: {} })
  })
  it('sends one entry per phase, null for a blank phase, kW only when typed', () => {
    const d = initialDcDraft(true)
    d.racks[1] = { halls: '2', pdus: '5', racks: '10', kw: '' }
    expect((dcLoadBody(d, 'eh_datacenter_staged').dc_load as { racks: unknown }).racks)
      .toEqual([null, { halls: 2, pdus_per_hall: 5, racks_per_pdu: 10 }, null])
  })
  it('refuses a half-filled or fractional phase, naming the field', () => {
    const d = initialDcDraft()
    d.racks[0] = { halls: '2', pdus: '', racks: '10', kw: '' }
    expect(validateDc(d, 'eh_datacenter').racks).toMatch(/^Hall, PDU and rack breakdown: /)
    d.racks[0] = { halls: '2.5', pdus: '5', racks: '10', kw: '' }
    expect(validateDc(d, 'eh_datacenter').racks).toBeTruthy()
  })
})
