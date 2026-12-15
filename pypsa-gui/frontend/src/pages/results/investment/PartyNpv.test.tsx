import { afterEach, describe, expect, it } from 'vitest'
import { cleanup, render, screen } from '@testing-library/react'
import type { InvestmentCaseReportPayload } from '../../../api/types'
import PartyNpv, { partyNpvRows } from './PartyNpv'

const report = (party_npv: unknown) => ({
  sections: { participants: { state: 'ok', payload: { owner: 'site', party_npv } } },
}) as unknown as InvestmentCaseReportPayload

afterEach(cleanup)

describe('PartyNpv (K4)', () => {
  it("shows each party's NPV, and a party it cannot value as not established, never 0", () => {
    render(<PartyNpv report={report([
      { participant: 'tenant', npv: 1234567, reason: null, incremental: true, basis: 'pre-tax operating cash' },
      { participant: 'landlord', npv: null, reason: 'party_lines_outside_owner_case', incremental: true, basis: 'x' },
    ])} />)
    expect(screen.getByTestId('ic-party-npv-tenant').getAttribute('data-established')).toBe('true')
    expect(screen.getByTestId('ic-party-npv-tenant').textContent).toMatch(/1[.,]2/)
    const ll = screen.getByTestId('ic-party-npv-landlord')
    expect(ll.textContent).toBe('not established (has money flows with parties other than the owner)')
    expect(screen.getByTestId('ic-party-npv-basis').textContent).toContain('same counterfactual')
  })

  it('renders nothing for a single-party case or a malformed payload', () => {
    expect(partyNpvRows(report(undefined))).toEqual([])
    expect(partyNpvRows(report([{ npv: 3 }, null]))).toEqual([])
    const { container } = render(<PartyNpv report={report([])} />)
    expect(container.innerHTML).toBe('')
  })
})
