// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { expect, it, vi } from 'vitest'
import type { DataTableProps, FailedProps, LoadingProps, ViewOnlyProps } from '../../ui/contracts'
import { CalculationSettingsPage, type CalculationSettingsPageProps } from './CalculationSettingsPage'

function Table<Row>({ label, rows, columns, rowId }: DataTableProps<Row>) {
  return <table aria-label={label}><tbody>{rows.map(row => (
    <tr key={rowId(row)}>{columns.map(col => <td key={col.id}>{col.show ? col.show(row) : String(col.value(row))}</td>)}</tr>
  ))}</tbody></table>
}

const parts = {
  DataTable: Table,
  Loading: ({ state, what, ...props }: LoadingProps) => (
    <div role="status">{state} {what}{'onRetry' in props && <button onClick={props.onRetry}>Retry</button>}</div>
  ),
  Failed: ({ title, cause }: FailedProps) => <div role="alert">{title} {cause}</div>,
  ViewOnly: ({ reason, holder }: ViewOnlyProps) => <div role="status">{reason} {holder}</div>,
}

const config = {
  solve_strategy: 'full',
  lf_aggregate_future: false,
  mip_gap: 0.02,
  solver_name: 'highs',
  transmission_losses: false,
}

function renderPage(mode: 'guided' | 'expert', overrides: Partial<CalculationSettingsPageProps> = {}) {
  const save = vi.fn<CalculationSettingsPageProps['onSave']>()
    .mockImplementation(async patch => ({ state: 'saved', config: { ...config, ...patch } }))
  const props: CalculationSettingsPageProps = {
    projectKey: 'example',
    stageCount: 3,
    read: { state: 'ready', config },
    parts,
    sources: { mip_gap: 'template', solver_name: 'yours' },
    onSave: save,
    ...overrides,
  }
  const page = (next: CalculationSettingsPageProps) => (
    <main data-size={mode}><CalculationSettingsPage {...next} /></main>
  )
  const result = render(page(props))
  return { ...result, update: (next: Partial<CalculationSettingsPageProps>) => result.rerender(page({ ...props, ...next })), save }
}

function changeWay(mode: 'guided' | 'expert') {
  const panel = within(screen.getByTestId(`calculation-${mode}`))
  if (mode === 'guided') fireEvent.click(panel.getByRole('button', { name: /How the years are planned/ }))
  fireEvent.click(panel.getByRole('radio', { name: 'Stage by stage with a look ahead' }))
}

function clickSave() {
  fireEvent.click(screen.getByRole('button', { name: 'Save settings' }))
}

it('sends the same changed fields in Guided and Expert and waits for server freshness', async () => {
  const guided = renderPage('guided')
  changeWay('guided')
  clickSave()
  await waitFor(() => expect(guided.save).toHaveBeenCalledOnce())
  await waitFor(() => expect(screen.getByRole('button', { name: 'Save settings' }).getAttribute('aria-disabled')).toBe('true'))
  expect(screen.queryByText('Example results are out of date.')).toBeNull()
  guided.update({ outOfDate: 'Example results are out of date.' })
  expect(screen.getByText('Example results are out of date.')).toBeTruthy()
  guided.unmount()
  const expert = renderPage('expert')
  changeWay('expert')
  clickSave()
  await waitFor(() => expect(expert.save).toHaveBeenCalledOnce())
  await waitFor(() => expect(screen.getByRole('button', { name: 'Save settings' }).getAttribute('aria-disabled')).toBe('true'))
  expect(expert.save.mock.calls).toEqual(guided.save.mock.calls)
  expect(expert.save).toHaveBeenCalledWith({ solve_strategy: 'myopic', lf_aggregate_future: true })
})

it('shows a stored odd combination without writing on opening or closing', () => {
  const { save } = renderPage('guided', {
    read: { state: 'ready', config: { ...config, solve_strategy: 'rolling', lf_time_base: 'monthly_linked' } },
  })
  const guided = within(screen.getByTestId('calculation-guided'))
  const toggle = guided.getByRole('button', { name: /How the years are planned/ })
  expect(toggle.textContent).toContain('Hours in windows')
  expect(toggle.textContent).toContain('Monthly sample days')
  fireEvent.click(toggle)
  fireEvent.click(toggle)
  clickSave()
  expect(save).not.toHaveBeenCalled()
  expect(screen.queryByRole('button', { name: /^Hours in windows/ })).toBeNull()
  expect(screen.queryByRole('radio', { name: 'Quick preview' })).toBeNull()
})

it('hides the years question with one year and verifies the windows fields', async () => {
  const { save } = renderPage('expert', {
    stageCount: 1,
    read: { state: 'ready', config: { ...config, solve_strategy: 'rolling', rolling_horizon: 96, rolling_overlap: 12 } },
  })
  expect(screen.queryByText('How the years are planned')).toBeNull()
  expect(screen.queryByText('How are the years planned?')).toBeNull()
  fireEvent.click(screen.getByRole('button', { name: /^Hours in windows/ }))
  const overlap = screen.getByRole('textbox', { name: 'Window overlap' })
  fireEvent.change(overlap, { target: { value: '96' } })
  expect(overlap.getAttribute('aria-invalid')).toBe('true')
  clickSave()
  expect(save).not.toHaveBeenCalled()
  fireEvent.change(overlap, { target: { value: '0' } })
  clickSave()
  await waitFor(() => expect(save).toHaveBeenCalledWith({ rolling_overlap: 0 }))
})

it('shows the server refusal and supplied estimate on the corresponding planning cards', () => {
  const { save } = renderPage('expert', {
    planning: {
      allYears: { minutes: 47, memory: 'Example memory' },
      lookAhead: { refusal: 'Example refusal from the server.' },
    },
  })
  const expert = within(screen.getByTestId('calculation-expert'))
  const ways = within(expert.getByRole('radiogroup', { name: 'How the years are planned' }))
  expect(ways.getByText(/47 min.*Example memory/)).toBeTruthy()
  expect(ways.getByText('Example refusal from the server.')).toBeTruthy()
  expect(ways.getAllByText('Not known yet')).toHaveLength(2)
  fireEvent.click(ways.getByRole('radio', { name: 'Stage by stage with a look ahead' }))
  clickSave()
  expect(save).not.toHaveBeenCalled()
})

it('shows the stated hours basis and keeps existing sample-day settings visible on a one-year project', () => {
  renderPage('expert', {
    stageCount: 1,
    hours: { title: 'Example hours', text: 'Example time basis from the caller.' },
    read: { state: 'ready', config: { ...config, lf_time_base: 'monthly_linked', lf_linkage: true } },
  })
  const expert = within(screen.getByTestId('calculation-expert'))
  expect(expert.getByRole('radio', { name: 'Example hours' }).getAttribute('aria-disabled')).toBe('true')
  expect(expert.getByText('Example time basis from the caller.')).toBeTruthy()
  expect(expert.getByText(/Current settings.*Monthly sample days.*Days linked/)).toBeTruthy()
})

it('reverts only pending edits and reads the configuration returned by a successful save', async () => {
  const onSave = vi.fn<CalculationSettingsPageProps['onSave']>()
    .mockResolvedValue({ state: 'saved', config: { ...config, mip_gap: 0.1 } })
  renderPage('expert', { onSave })
  fireEvent.click(screen.getByRole('button', { name: /^Accuracy/ }))
  const gap = screen.getByRole('textbox', { name: 'Relative gap' }) as HTMLInputElement
  fireEvent.change(gap, { target: { value: '0.15' } })
  fireEvent.click(screen.getByRole('button', { name: 'Revert edits' }))
  expect(gap.value).toBe('0.02')
  expect(onSave).not.toHaveBeenCalled()
  fireEvent.change(gap, { target: { value: '0.11' } })
  clickSave()
  await waitFor(() => expect(gap.value).toBe('0.1'))
  expect(onSave).toHaveBeenCalledWith({ mip_gap: 0.11 })
})

it('shows a failed read without any editable defaults and retries the existing read', () => {
  const retry = vi.fn()
  const { update, save } = renderPage('guided', { read: { state: 'unreadable', onRetry: retry } })
  expect(screen.getByRole('status').textContent).toContain('unreadable')
  expect(screen.queryByRole('textbox')).toBeNull()
  expect(screen.queryByRole('button', { name: 'Save settings' })).toBeNull()
  expect(save).not.toHaveBeenCalled()
  fireEvent.click(screen.getByRole('button', { name: 'Retry' }))
  expect(retry).toHaveBeenCalledOnce()
  update({ read: { state: 'loading' } })
  expect(screen.getByRole('status').textContent).toContain('loading')
  update({ read: { state: 'ready', config } })
  expect(screen.getByRole('button', { name: 'Save settings' })).toBeTruthy()
})

it('keeps a refused draft, sends one in-flight request, and can retry the same edit', async () => {
  let respond: (result: Awaited<ReturnType<CalculationSettingsPageProps['onSave']>>) => void = () => {}
  const save = vi.fn<CalculationSettingsPageProps['onSave']>()
    .mockImplementationOnce(() => new Promise(resolve => { respond = resolve }))
    .mockResolvedValueOnce({ state: 'saved', config: { ...config, mip_gap: 0 } })
  renderPage('expert', { onSave: save })
  fireEvent.click(screen.getByRole('button', { name: /Accuracy.*Template/ }))
  const gap = screen.getByRole('textbox', { name: 'Relative gap' })
  fireEvent.change(gap, { target: { value: '0' } })
  clickSave()
  clickSave()
  expect(save).toHaveBeenCalledOnce()
  respond({ state: 'refused', sentence: 'Example refusal to save.' })
  expect(await screen.findByText(/Example refusal to save/)).toBeTruthy()
  expect((gap as HTMLInputElement).value).toBe('0')
  clickSave()
  await waitFor(() => expect(screen.queryByText(/Example refusal to save/)).toBeNull())
  expect(save.mock.calls).toEqual([[{ mip_gap: 0 }], [{ mip_gap: 0 }]])
})

it.each(['locked-by-user', 'solving', 'viewer'] as const)('blocks edits while %s and still shows the settings', reason => {
  const { save } = renderPage('guided', { viewOnly: { reason, holder: 'Example editor' }, solvers: [{ id: 'highs', label: 'HiGHS' }] })
  expect(screen.getByText(new RegExp(reason))).toBeTruthy()
  fireEvent.click(screen.getByRole('button', { name: /Solver.*Yours/ }))
  const solver = screen.getByRole<HTMLInputElement>('textbox', { name: 'Solver' })
  expect(solver.readOnly).toBe(true)
  expect(solver.value).toBe('HiGHS')
  changeWay('guided')
  clickSave()
  expect(save).not.toHaveBeenCalled()
})

it('uses the supplied main input links and scope ticks, methods, states and dependencies', () => {
  const change = vi.fn()
  const scopeChange = vi.fn()
  const changeReduction = vi.fn()
  renderPage('expert', {
    mainInputs: [{ id: 'place', label: 'Place', value: { text: 'Example place' }, onChange: change }],
    networkReduction: { id: 'reduction', label: 'Reduction', value: { text: 'Example method' },
      source: { kind: 'template' }, onChange: changeReduction },
    scopeRows: [
      { id: 'sizing', label: 'Sizing', method: 'Example method', status: { kind: 'neutral', word: 'Example state' },
        checked: true, onChange: scopeChange },
      { id: 'grid', label: 'Grid checks', method: 'Example grid method', status: { kind: 'neutral', word: 'Waiting' },
        checked: false, dependency: 'Example grid checks need load flow.' },
    ],
  })
  const expert = within(screen.getByTestId('calculation-expert'))
  fireEvent.click(expert.getByRole('button', { name: 'Change Place' }))
  expect(change).toHaveBeenCalledOnce()
  const sizing = expert.getByRole('checkbox', { name: 'Sizing' })
  expect((sizing as HTMLInputElement).checked).toBe(true)
  expect(expert.getByText('Example method')).toBeTruthy()
  expect(expert.getByText('Example state')).toBeTruthy()
  expect(expert.getByText('Example grid checks need load flow.')).toBeTruthy()
  expect(expert.getByRole('checkbox', { name: 'Grid checks' }).getAttribute('aria-disabled')).toBe('true')
  fireEvent.click(sizing)
  expect(scopeChange).toHaveBeenCalledWith(false)
  fireEvent.click(screen.getByRole('button', { name: /Network reduction.*Template/ }))
  fireEvent.click(screen.getByRole('button', { name: 'Change Reduction' }))
  expect(changeReduction).toHaveBeenCalledOnce()
})
