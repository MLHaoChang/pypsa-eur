// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { fireEvent, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { expect, it, vi } from 'vitest'
import type { Stage } from '../contracts'
import { Calculating } from './Calculating'
import { Empty } from './Empty'
import { Failed } from './Failed'
import { GoalMissed, NotDecided } from './GoalStates'
import { Loading } from './Loading'
import { NoMapService } from './NoMapService'
import { OutOfDate } from './OutOfDate'
import { PartlyFinished } from './PartlyFinished'
import { SmallWindow } from './SmallWindow'
import { ViewOnly } from './ViewOnly'

const stages: readonly Stage[] = [
  { id: 'a', text: 'Example site ready?', state: 'done' },
  { id: 'b', text: 'Example plan ready?', state: 'running', detail: 'Example stage detail' },
  { id: 'c', text: 'Example budgets checked?', state: 'waiting' },
  { id: 'd', text: 'Example supply checked?', state: 'stopped' },
  { id: 'e', text: 'Example options checked?', state: 'skipped' },
]

it('shows the empty message and both caller-provided actions', async () => {
  const add = vi.fn()
  const choose = vi.fn()
  const user = userEvent.setup()
  render(<Empty text="Nothing here yet" action={{ label: 'Add example', onClick: add }}
    second={{ label: 'Choose an example', onClick: choose }} />)
  expect(screen.getByRole('status').textContent).toContain('Nothing here yet')
  await user.tab()
  await user.keyboard('{Enter}')
  expect(add).toHaveBeenCalledTimes(1)
  await user.tab()
  await user.keyboard('{Enter}')
  expect(choose).toHaveBeenCalledTimes(1)
})

it.each(['rows', 'cards', 'chart', 'form', undefined] as const)('shows a busy %s placeholder with reduced-motion-safe animation', shape => {
  const { container } = render(<Loading state="loading" what="Example data" shape={shape} />)
  expect(screen.getAllByRole('status')).toHaveLength(1)
  expect(screen.getByRole('status').textContent).toContain('Example data')
  expect(screen.getByRole('region', { name: /Example data/, busy: true })).toBeTruthy()
  const placeholder = container.querySelector(`[data-placeholder="${shape ?? 'rows'}"]`)
  expect(placeholder?.classList.contains('motion-safe:animate-pulse')).toBe(true)
})

it('keeps an unreadable result distinct from one that has yet to run', () => {
  const retry = vi.fn()
  const run = vi.fn()
  const { rerender, container } = render(<Loading state="unreadable" what="Example failed read" onRetry={retry} />)
  expect(screen.getByRole('status').textContent).toContain('could not be read')
  fireEvent.click(screen.getByRole('button', { name: 'Try again' }))
  expect(retry).toHaveBeenCalledTimes(1)
  expect(container.querySelector('.text-passed, .lucide-check, progress')).toBeNull()
  rerender(<Loading state="notRun" what="Example result" action={{ label: 'Run example', onClick: run }} />)
  expect(screen.getByRole('status').textContent).toContain('has not run')
  expect(screen.queryByRole('button', { name: 'Try again' })).toBeNull()
  fireEvent.click(screen.getByRole('button', { name: 'Run example' }))
  expect(run).toHaveBeenCalledTimes(1)
})

it('announces calculating once with indeterminate time and lists named stages', () => {
  render(<Calculating stages={stages} progress={null} timeLeft={null} mayClose={false} />)
  expect(screen.getAllByRole('status')).toHaveLength(1)
  expect(screen.getByRole('status').textContent).toMatch(/time not known yet/i)
  expect(screen.getByRole('progressbar', { name: /calculation progress/i }).hasAttribute('value')).toBe(false)
  expect(screen.queryByRole('button', { name: /stop calculation/i })).toBeNull()
  expect(screen.queryByText(/may close the window/i)).toBeNull()
  const list = screen.getByRole('list', { name: /stages/i })
  for (const [index, state] of ['Done', 'Now', 'Waiting', 'Stopped', 'Skipped'].entries()) {
    expect(within(list).getAllByRole('listitem')[index].textContent).toContain(state)
  }
  expect(within(list).getByText('Example stage detail')).toBeTruthy()
})

it('shows known progress, permission to close and a keyboard-reachable guarded stop', async () => {
  const abort = vi.fn()
  const user = userEvent.setup()
  const base = { stages, progress: 0.42, timeLeft: 'About 4 minutes left', mayClose: true, onAbort: abort }
  const { rerender } = render(<Calculating {...base} />)
  expect(screen.getByRole('progressbar', { name: /calculation progress/i }).getAttribute('value')).toBe('0.42')
  expect(screen.getByText(base.timeLeft)).toBeTruthy()
  expect(screen.getByText(/may close the window/i)).toBeTruthy()
  await user.tab()
  expect(document.activeElement).toBe(screen.getByRole('button', { name: /stop calculation.*inputs.*result/i }))
  await user.keyboard('{Enter}')
  expect(abort).toHaveBeenCalledTimes(1)
  rerender(<Calculating {...base} stopping />)
  const stop = screen.getByRole('button', { name: /stop calculation/i })
  expect(stop.getAttribute('aria-disabled')).toBe('true')
  fireEvent.click(stop)
  expect(abort).toHaveBeenCalledTimes(1)
})

it('exposes a known percentage only with known time and rejects a damaged percentage', () => {
  const { rerender } = render(<Calculating stages={[]} progress={0.5} timeLeft={null} mayClose={false} />)
  expect(screen.getByRole('progressbar').hasAttribute('value')).toBe(false)
  rerender(<Calculating stages={[]} progress={NaN} timeLeft="Example estimate" mayClose={false} />)
  expect(screen.getByRole('progressbar').hasAttribute('value')).toBe(false)
})

it('names finished and open parts, explains the cause and offers the next action', () => {
  const next = vi.fn()
  render(<PartlyFinished finished={['Example site']} open={['Example pricing']} cause="Example source pending"
    action={{ label: 'Go on', onClick: next }} />)
  expect(screen.getByRole('status', { name: /partly finished/i }).textContent).toContain('Example source pending')
  expect(within(screen.getByRole('list', { name: 'Finished' })).getByText('Example site')).toBeTruthy()
  expect(within(screen.getByRole('list', { name: 'Still open' })).getByText('Example pricing')).toBeTruthy()
  fireEvent.click(screen.getByRole('button', { name: 'Go on' }))
  expect(next).toHaveBeenCalledTimes(1)
})

it('announces a failure once, presents one primary fix and gates the saved sentence on its prop', () => {
  const fix = vi.fn()
  const retry = vi.fn()
  const open = vi.fn()
  const cause = '<b>Example cause</b> ' + 'Example long reason '.repeat(30).trim()
  const base = { title: 'The calculation stopped', cause, fix: { label: 'Allow example', onClick: fix },
    others: [{ label: 'Try again', onClick: retry }], stages, toInput: { label: 'Open relevant input', onClick: open } }
  const { rerender, container } = render(<Failed {...base} />)
  expect(screen.getAllByRole('alert')).toHaveLength(1)
  expect(screen.getByRole('alert').textContent).toContain(cause)
  expect(screen.getByText(cause).classList.contains('wrap-anywhere')).toBe(true)
  expect(container.querySelector('b')).toBeNull()
  expect(screen.queryByText(/your inputs are saved/i)).toBeNull()
  expect(container.querySelectorAll('[data-main-button]')).toHaveLength(1)
  for (const [label, callback] of [['Allow example', fix], ['Try again', retry], ['Open relevant input', open]] as const) {
    fireEvent.click(screen.getByRole('button', { name: label }))
    expect(callback).toHaveBeenCalledTimes(1)
  }
  rerender(<Failed {...base} kept="Your inputs are saved. Nothing was changed." details="<img> Example debug" />)
  expect(screen.getByText(/your inputs are saved/i)).toBeTruthy()
  const details = container.querySelector('details')!
  expect(details.open).toBe(false)
  fireEvent.click(screen.getByText('Details'))
  expect(details.open).toBe(true)
  expect(screen.getByText('<img> Example debug')).toBeTruthy()
  expect(details.querySelector('img')).toBeNull()
})

it('marks stale results with a single polite announcement and no passing sign', () => {
  const calculate = vi.fn()
  const { container } = render(<><p>Example old figure: 8 MW</p><OutOfDate changed={['Example inputs changed']}
    calculate={{ label: 'Calculate again', onClick: calculate }} /></>)
  expect(screen.getByRole('status', { name: /out of date.*example inputs changed/i })).toBeTruthy()
  expect(screen.getByText('Example old figure: 8 MW')).toBeTruthy()
  expect(container.querySelector('.text-passed, .lucide-check')).toBeNull()
  fireEvent.click(screen.getByRole('button', { name: 'Calculate again' }))
  expect(calculate).toHaveBeenCalledTimes(1)
})

it('shows the caller’s exact goal, measured value, range, year, need and distance', () => {
  const open = vi.fn()
  render(<GoalMissed goal="At most 5 hours" value={{ text: '7.2', unit: 'h' }} range="6 to 8 h"
    worstYear="Example year 2040" need="Example supply" distance="2.2 hours over the goal" onOpen={open} />)
  const status = screen.getByRole('status', { name: /goal missed/i })
  for (const value of ['At most 5 hours', '7.2 h', '6 to 8 h', 'Example year 2040', 'Example supply', '2.2 hours over the goal']) {
    expect(status.textContent).toContain(value)
  }
  fireEvent.click(screen.getByRole('button', { name: /open matching result/i }))
  expect(open).toHaveBeenCalledTimes(1)
})

it('not decided reports what is missing without a passing or failing style', () => {
  const { container } = render(<NotDecided goal="At most 5 hours" value={{ text: null }} why="Example demand missing" />)
  const status = screen.getByRole('status', { name: /not decided/i })
  expect(status.textContent).toContain('Example demand missing')
  expect(status.textContent).toContain('not calculated')
  expect(status.textContent).not.toContain('0')
  expect(container.querySelector('.text-passed, .text-failed, .lucide-check')).toBeNull()
})

it.each([
  ['viewer', undefined, /view this project/i],
  ['locked-by-user', 'Example colleague', /example colleague.*editing/i],
  ['locked-by-user', null, /someone else.*editing/i],
  ['solving', undefined, /calculation is running/i],
] as const)('gives the reason for view-only state (%s)', (reason, holder, text) => {
  const ask = vi.fn()
  render(<ViewOnly reason={reason} holder={holder} onAskPermission={reason === 'viewer' ? ask : undefined} />)
  expect(screen.getByRole('status', { name: 'View only' }).textContent).toMatch(text)
  if (reason === 'viewer') {
    fireEvent.click(screen.getByRole('button', { name: 'Ask for permission' }))
    expect(ask).toHaveBeenCalledTimes(1)
  } else {
    expect(screen.queryByRole('button', { name: 'Ask for permission' })).toBeNull()
  }
})

it('lets the planner switch to the diagram or retry without maps', () => {
  const diagram = vi.fn()
  const retry = vi.fn()
  render(<NoMapService service="Example map provider" onDiagram={diagram} onRetry={retry} />)
  const status = screen.getByRole('status')
  expect(status.textContent).toMatch(/Example map provider/)
  expect(status.textContent).toMatch(/diagram and tables/i)
  fireEvent.click(screen.getByRole('button', { name: /open diagram/i }))
  fireEvent.click(screen.getByRole('button', { name: 'Try again' }))
  expect(diagram).toHaveBeenCalledTimes(1)
  expect(retry).toHaveBeenCalledTimes(1)
})

it('keeps the supplied folded steps and main view available in a small window', () => {
  render(<SmallWindow steps={<nav aria-label="Example steps"><button>Show steps</button></nav>}>
    <p>Example main data</p>
  </SmallWindow>)
  expect(screen.getByRole('status', { name: 'Small window' })).toBeTruthy()
  expect(screen.getByRole('navigation', { name: 'Example steps' })).toBeTruthy()
  expect(screen.getByText('Example main data')).toBeTruthy()
})
