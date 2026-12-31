import { afterEach, describe, expect, it } from 'vitest'
import { cleanup, render, screen, within } from '@testing-library/react'
import type { InvestmentCaseReportPayload } from '../../../api/types'
import PartyNpv, { partyNpvRows } from './PartyNpv'

const report = (party_npv: unknown) => ({
  sections: { project: { status: 'ok', payload: { currency: 'EUR' } }, participants: { state: 'ok', payload: { owner: 'site', party_npv } } },
  inputs: { currency: 'EUR' },
}) as unknown as InvestmentCaseReportPayload

afterEach(cleanup)

describe('PartyNpv (K4)', () => {
  it("shows each party's NPV, and a party it cannot value as not established, never 0", () => {
    render(<PartyNpv report={report([
      { participant: 'tenant', npv: 1234567, reason: null, incremental: true, basis: 'pre-tax operating cash' },
      { participant: 'landlord', npv: null, reason: 'party_lines_outside_owner_case', incremental: true, basis: 'x' },
    ])} />)
    expect(screen.getByTestId('ic-party-npv-tenant').getAttribute('data-established')).toBe('true')
    expect(screen.getByTestId('ic-party-npv-tenant').textContent).toBe('€\u00a01.2\u00a0m')
    const ll = screen.getByTestId('ic-party-npv-landlord')
    expect(ll.textContent).toBe("Not established: it has cash outside the owner's case.")
    const basis = screen.getByTestId('ic-party-npv-basis').textContent
    expect(basis).toContain("Pre-tax operating cash with the owner, at the owner case's WACC.")
    expect(basis).toContain('Assumed')
    expect(screen.getByTestId('ic-party-npv-edit-link').textContent).toBe('Edit in section 7 ›')
  })

  it('writes a loss with its sign first, in the headlines\' notation', () => {
    render(<PartyNpv report={report([{ participant: 'tenant', npv: -350_000, reason: null }])} />)
    expect(screen.getByTestId('ic-party-npv-tenant').textContent).toMatch(/^-€\u00a0350\u00a0k$/)
  })

  it('reads the residue of two equal legs as zero, never a signed fraction', () => {
    render(<PartyNpv report={report([{ participant: 'landlord', npv: -0.000106, reason: null }])} />)
    const cell = screen.getByTestId('ic-party-npv-landlord').textContent ?? ''
    expect(cell).not.toMatch(/-|0\.0/)
    expect(cell).toMatch(/^€\u00a00/)
  })

  it('names each party as the board does, the id where no name is stored', () => {
    render(<PartyNpv names={{ landlord: 'Landlord Ltd' }} report={report([
      { participant: 'landlord', npv: 1000, reason: null },
      { participant: 'tenant', npv: 2000, reason: null },
    ])} />)
    const terms = [...document.querySelectorAll('dt')].map(d => d.textContent)
    expect(terms).toContain('Landlord Ltd')
    expect(terms).toContain('Tenant')
  })

  it('renders nothing for a single-party case or a malformed payload', () => {
    expect(partyNpvRows(report(undefined))).toEqual([])
    expect(partyNpvRows(report([{ npv: 3 }, null]))).toEqual([])
    const { container } = render(<PartyNpv report={report([])} />)
    expect(container.innerHTML).toBe('')
  })

  it('puts the Finance inputs link on the line when the WACC is missing', () => {
    render(<PartyNpv report={report([{ participant: 'tenant', npv: null, reason: 'wacc_nominal_missing' }])} />)
    const row = screen.getByTestId('ic-party-npv-tenant')
    expect(row.textContent).toMatch(/^Not established: the WACC is not set\.\s*Finance inputs ›$/)
    expect(within(row).getByTestId('ic-party-npv-finance-link')).toBeTruthy()
  })
})
