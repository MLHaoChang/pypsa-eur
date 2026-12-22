// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { campusApi } from '../../api/campusElectrical'
import { useUIStore } from '../../store/uiStore'
import { AfterRunChecks } from './AfterRunChecks'

vi.mock('../../api/campusElectrical', async orig => ({ ...(await orig<object>()), campusApi: { state: vi.fn() } }))
const mount = (state: string) => render(
  <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
    <AfterRunChecks count={{ after_run: { state } }} />
  </QueryClientProvider>)

afterEach(cleanup)
describe('AfterRunChecks', () => {
  it('a failed read says so, never "Not run yet"', async () => {
    useUIStore.setState({ currentProject: 'P' })
    vi.mocked(campusApi.state).mockRejectedValue(new Error('500'))
    mount('ready')
    await waitFor(() => expect(screen.getByTestId('gr-after-run-error').textContent)
      .toBe('The after-run checks could not be read. Try again in a moment.'))
    expect(screen.queryByTestId('gr-after-run-empty')).toBeNull()
  })
  it('a check that is not judged keeps its row and never reads pass', async () => {
    useUIStore.setState({ currentProject: 'P' })
    vi.mocked(campusApi.state).mockResolvedValue({ results: { compliance: [{ check: 'transformer_loading', status_as_is: 'unknown', status_with_measures: 'unknown',
      detail: 'Not judged: … As drawn: 80 % loaded', not_judged: 'the project does not say whether two links are one connection.' },
    { check: 'campus_voltage', status_as_is: 'unknown', status_with_measures: 'unknown',
      detail: 'Not judged: …', not_judged: 'the project does not say whether two links are one connection.' }] } } as never)
    mount('ready')
    await waitFor(() => expect(screen.getByTestId('gr-after-run-transformer_loading').textContent).toContain('not checked'))
    for (const c of ['transformer_loading', 'campus_voltage']) {
      expect(screen.getByTestId(`gr-after-run-${c}`).textContent).toContain('Two links may be one connection.')
    }
    // the whole reason stands once, without a row's own figures
    expect(screen.getAllByTestId('gr-after-run-why').map(e => e.textContent))
      .toEqual(['The project does not say whether two links are one connection.'])
  })
  it('with the assets bought, the reason is the re-solved row\'s, and any other detail stays off the card', async () => {
    useUIStore.setState({ currentProject: 'P' })
    const row = { status_as_is: 'unknown', status_with_measures: 'unknown', detail: 'as is' }
    vi.mocked(campusApi.state).mockResolvedValue({ results: { compliance_invested: [
      { ...row, check: 'pcc_reactive', detail_with_measures: 'x', not_judged: 're-solved.' },
      { ...row, check: 'pcc_voltage', detail_with_measures: 'no limit in the grid code' }] } } as never)
    mount('ready')
    await waitFor(() => expect(screen.getByTestId('gr-after-run-why').textContent).toBe('Re-solved.'))
    expect(screen.getByTestId('gr-after-run-pcc_voltage').textContent).toMatch(/not checked$/)
    expect(screen.getByTestId('gr-after-run-basis').textContent).toBe('With the purchased assets, re-solved.')
  })
  it('an unknown check reads generically, not as its key', async () => {
    useUIStore.setState({ currentProject: 'P' })
    vi.mocked(campusApi.state).mockResolvedValue({ results: { compliance: [{ check: 'x_new', status_as_is: 'pass', status_with_measures: 'pass' }] } } as never)
    mount('ready')
    await waitFor(() => expect(screen.getByTestId('gr-after-run-x_new').textContent).toContain('Grid check'))
    expect(screen.getByTestId('gr-after-run-x_new').textContent).not.toContain('x_new')
    expect(screen.getByTestId('gr-after-run-basis').textContent).toBe('With the recommended measures.')
  })
})
