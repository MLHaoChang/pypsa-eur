import { afterEach, describe, expect, it } from 'vitest'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import type { CashflowLine, InvestmentCaseReportPayload } from '../../../api/types'
import PartyView, { partyLineRows } from './PartyView'

// Hand oracle: the design cuts the bill's energy charge from 1000 to 600 a
// year for 2 years; landlord pays 70 %, tenant 30 %. Owner pays the bill
// (owner amount -a) and the counterfactual is written with the sign reversed.
const line = (counterparty: string, amount: number, cf = false, year = 1): CashflowLine => ({
  year, participant: 'site', counterparty, value_stream: 'network_energy', tariff_item: null,
  amount, provenance: { source: cf ? 'counterfactual:bill' : 'bill', mode: 'pf' },
}) as CashflowLine
const lines = [
  ...[1, 2].flatMap(y => [
    line('landlord', 420, false, y), line('tenant', 180, false, y),   // owner receives 70/30 of 600
    line('landlord', -700, true, y), line('tenant', -300, true, y),   // BAU 1000, written reversed
  ]),
]
const report = (npvs: [number | null, number | null]) => ({
  sections: { participants: { state: 'ok', payload: { owner: 'site', party_npv: [
    { participant: 'landlord', npv: npvs[0], reason: npvs[0] === null ? 'wacc_nominal_missing' : null, incremental: true },
    { participant: 'tenant', npv: npvs[1], reason: null, incremental: true },
  ] } } },
  inputs: { currency: 'EUR' }, cashflow_lines: lines,
}) as unknown as InvestmentCaseReportPayload

afterEach(cleanup)

describe('PartyView (K5)', () => {
  it('reads each party from its own side: with the design, today, change', () => {
    expect(partyLineRows(lines, 'landlord')).toEqual([
      { label: 'Network energy charge', withDesign: -840, bau: -1400, change: 560 }])
    expect(partyLineRows(lines, 'Tenant ')).toEqual([
      { label: 'Network energy charge', withDesign: -360, bau: -600, change: 240 }])
  })

  it('labels an energy-import line with no tariff item as outside the bill', () => {
    // Hand oracle: tenant 30 % of a 450 commodity cost = 135 paid; BAU 0.
    const imp = [
      { ...line('tenant', 135), value_stream: 'energy_import' },
      { ...line('tenant', 100), value_stream: 'energy_import', tariff_item: 'e1' },
    ] as CashflowLine[]
    const rows = partyLineRows(imp, 'tenant')
    expect(rows.find(r => r.label === 'Energy import, outside the bill'))
      .toEqual({ label: 'Energy import, outside the bill', withDesign: -135, bau: 0, change: -135 })
    expect(rows.some(r => r.label === 'Energy import')).toBe(false)
  })

  it('shows the chosen party, its NPV from the payload and a switcher', () => {
    render(<PartyView names={{ landlord: 'Landlord Ltd' }} report={report([5000, 2000])} />)
    expect(screen.getByTestId('ic-party-view-npv').textContent).toBe('NPV: see above.')
    expect(screen.getByTestId('ic-party-view-line').textContent).toContain('Network energy charge')
    expect(screen.getByTestId('ic-party-view-line').textContent).not.toMatch(/bill:|network_energy/)
    fireEvent.change(screen.getByTestId('ic-party-view-select'), { target: { value: 'tenant' } })
    expect(screen.getByTestId('ic-party-view-line').textContent).toMatch(/-360.*-600.*240/)
  })

  it('lists the owner last, as the project case, with no line table', () => {
    render(<PartyView names={{ site: 'Landlord' }} report={report([5000, 2000])} />)
    fireEvent.change(screen.getByTestId('ic-party-view-select'), { target: { value: 'site' } })
    expect(screen.getByTestId('ic-party-view-owner').textContent).toBe('Landlord (owner): the project case above.')
    expect(screen.queryByTestId('ic-party-view-lines')).toBeNull()
  })

  it('reads a party it cannot value as not established, with the Finance link', () => {
    render(<PartyView report={report([null, 2000])} />)
    expect(screen.getByTestId('ic-party-view-npv').textContent).toContain('Not established: the WACC is not set.')
    expect(screen.getByTestId('ic-party-view-finance-link')).toBeTruthy()
  })
})
