import { afterEach, expect, it, vi } from 'vitest'
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import AssistantResultCard, { CHECK_START_MS, SCENE_UNKNOWN_KEY } from './AssistantResultCard'
import { useUIStore } from '../store/uiStore'
import { ACTIVITY_STATUS_WORDS, TOOL_OUTCOME_TITLES } from './activityWords'
afterEach(cleanup)
const task = { task_id: '0ba037fe-bc46-43d3-a9c2-9b587c9cd50e', title: 'Refine grid', status: 'ready',
  completed_steps: 2, total_steps: 4, next_step: { tool: 'wait_for_job', status: 'pending' } }
it('shows durable progress and sends ordinary resume/cancel requests', () => {
  useUIStore.setState({ uiMode: 'expert' })
  const onRequest = vi.fn()
  render(<AssistantResultCard result={{ _task: task }} disabled={false} onRequest={onRequest} />)
  expect(screen.getByText('Ready · 2 / 4 steps')).toBeTruthy()
  expect(screen.getByTestId('assistant-task-next').textContent).toBe('Next: wait_for_job (to do)')
  expect(screen.getByTestId('assistant-task-next').querySelector('.font-mono')!.textContent).toBe('wait_for_job')
  fireEvent.click(screen.getByText('Resume task'))
  expect(onRequest.mock.calls[0][0]).toContain(`resume_task with task_id ${task.task_id}`)
  fireEvent.click(screen.getByText('Cancel task'))
  expect(onRequest.mock.calls[1][0]).toContain('leave running jobs alone')
})
it('requires review for uncertain writes and disables controls during streaming', () => {
  const onRequest = vi.fn()
  render(<AssistantResultCard result={{ ...task, status: 'needs_review' }} disabled onRequest={onRequest} />)
  fireEvent.click(screen.getByText('Review task'))
  expect(onRequest).not.toHaveBeenCalled()
  expect(screen.getByText(/effects may already exist/)).toBeTruthy()
})
it('a proven partial mapping (R3) drops the "may already exist" warning it would contradict', () => {
  render(<AssistantResultCard result={{ ...task, status: 'needs_review', changes: ['it p_set 3 → 2 MW'],
    next_step: { id: 'apply', tool: 'site_scene_apply', status: 'uncertain', error_kind: 'revision_conflict' } }}
    disabled={false} onRequest={vi.fn()} />)
  expect(screen.getByTestId('task-partial-mapping')).toBeTruthy()
  expect(screen.queryByText(/effects may already exist/)).toBeNull()
})
it('a result carrying assurance metadata is never a card, so its link is not offered', () => {
  const url = '/api/projects/project-id/uploads/0123456789abcdef/blob'
  const { container } = render(<AssistantResultCard result={{ download_url: url, filename: 'chart.png',
    _assurance: { version: 1, outcome: 'submitted', evidence_ids: [] } }} disabled={false} onRequest={vi.fn()} />)
  expect(container.innerHTML).toBe('')
})
it('offers only authenticated project blob links', () => {
  const url = '/api/projects/project-id/uploads/0123456789abcdef/blob'
  const { rerender } = render(<AssistantResultCard result={{ download_url: url, filename: 'chart.png' }} disabled={false} onRequest={vi.fn()} />)
  expect(screen.getByTestId('assistant-file-download').getAttribute('href')).toBe(url)
  rerender(<AssistantResultCard result={{ download_url: 'javascript:alert(1)', filename: 'evil' }} disabled={false} onRequest={vi.fn()} />)
  expect(screen.queryByTestId('assistant-file-download')).toBeNull()
})
it('ignores ordinary results and malformed IDs', () => {
  const { container } = render(<AssistantResultCard result={{ task_id: '<script>', status: 'ready' }} disabled={false} onRequest={vi.fn()} />)
  expect(container.textContent).toBe('')
})

it('renders old/new engineering values before application confirmation', () => {
  render(<AssistantResultCard result={{ preview_id: 'preview', valid: true, changes_total: 1, diff: [
    { name: 'G1', attribute: 'marginal_cost', before: 10, after: 20, unit: 'currency/MWh' },
  ] }} disabled={false} onRequest={vi.fn()} />)
  expect(screen.getByRole('table').textContent).toContain('G1marginal_cost1020currency/MWh')
  expect(screen.getByText(/No network changes applied/)).toBeTruthy()
})

const waiting = { ...task, status: 'waiting_job',
  next_step: { id: 'run', tool: 'run_simulation', status: 'waiting', job_id: 'fg:0123abcd' } }

it('LC-12: a waiting plan shows elapsed time and Stop waiting, not Resume', () => {
  const onStop = vi.fn()
  render(<AssistantResultCard result={{ _task: waiting }} disabled={false} onRequest={vi.fn()}
    continuation={{ state: 'waiting', onStop }} />)
  expect(screen.getByTestId('task-continuation-line').textContent).toMatch(/^Waiting for the solve to finish · 0:00/)
  expect(screen.queryByText('Resume task')).toBeNull()
  fireEvent.click(screen.getByText('Stop waiting'))
  expect(onStop).toHaveBeenCalledTimes(1)
  expect(screen.getByText('Cancel task')).toBeTruthy()
})

it('LC-12: a held continuation offers Continue now; other states are plain lines', () => {
  const onContinueNow = vi.fn()
  const { rerender } = render(<AssistantResultCard result={{ _task: waiting }} disabled={false} onRequest={vi.fn()}
    continuation={{ state: 'held', onContinueNow }} />)
  expect(screen.getByTestId('task-continuation-line').textContent).toContain("I'll continue when you're ready")
  fireEvent.click(screen.getByText('Continue now'))
  expect(onContinueNow).toHaveBeenCalledTimes(1)
  rerender(<AssistantResultCard result={{ _task: waiting }} disabled={false} onRequest={vi.fn()}
    continuation={{ state: 'elsewhere', project: 'oj-grid' }} />)
  expect(screen.getByTestId('task-continuation-line').textContent).toBe("This plan's solve is in oj-grid: open it to continue")
  rerender(<AssistantResultCard result={{ _task: waiting }} disabled={false} onRequest={vi.fn()}
    continuation={{ state: 'continued' }} />)
  expect(screen.getByTestId('task-continuation-line').textContent).toBe('The solve finished · continued below')
  rerender(<AssistantResultCard result={{ _task: task }} disabled={false} onRequest={vi.fn()}
    continuation={{ state: 'continued' }} />)
  expect(screen.queryByTestId('task-continuation-line')).toBeNull()
})
it('LC-02: lists the plan steps with their states, the applied changes, and the waiting job ID', () => {
  useUIStore.setState({ uiMode: 'expert' })
  const plan = { ...task, status: 'waiting_job', completed_steps: 1, total_steps: 3,
    steps: [{ id: 'cap', tool: 'set_component_attribute', status: 'completed' },
      { id: 'solve', tool: 'solve_network', status: 'waiting' }, { id: 'chart', tool: 'create_chart', status: 'pending' }],
    next_step: { id: 'solve', tool: 'solve_network', status: 'waiting', job_id: 'job-42' },
    changes: ['Set G1 marginal cost 10 → 20 currency/MWh'] }
  render(<AssistantResultCard result={{ _task: plan }} disabled={false} onRequest={vi.fn()} />)
  const steps = screen.getAllByTestId('assistant-task-step')
  expect(steps.map(s => [s.dataset.status, s.textContent])).toEqual([
    ['completed', 'set_component_attribute · done'], ['waiting', 'solve_network · waiting for job job-42'],
    ['pending', 'create_chart · to do']])
  expect(steps[1].getAttribute('aria-current')).toBe('step')
  const applied = screen.getByTestId('assistant-task-applied')
  expect([...applied.querySelectorAll('li')].map(li => li.textContent)).toEqual(['Set G1 marginal cost 10 → 20 currency/MWh'])
  cleanup()
  // A waiting step that is not the next one has no job to name.
  render(<AssistantResultCard result={{ _task: { ...plan, next_step: plan.steps[2] } }} disabled={false} onRequest={vi.fn()} />)
  expect(screen.getAllByTestId('assistant-task-step')[1].textContent).toBe('solve_network · waiting for a job')
  cleanup()
  // Guided says what waits, without the job ID.
  useUIStore.setState({ uiMode: 'guided' })
  render(<AssistantResultCard result={{ _task: plan }} disabled={false} onRequest={vi.fn()} />)
  expect(screen.getAllByTestId('assistant-task-step')[1].textContent).toBe('solve_network · waiting for a background job')
  // Guided words the status and Next lines too; Expert keeps the stored ids (above).
  expect(screen.getByText('Waiting for a background job · 1 / 3 steps')).toBeTruthy()
  expect(screen.getByText('Next: solve_network (waiting for a background job)')).toBeTruthy()
  cleanup()
  render(<AssistantResultCard result={{ _task: { ...plan, status: 'ready', next_step: plan.steps[2] } }} disabled={false}
    onRequest={vi.fn()} toolWords={() => 'make a chart'} />)
  expect(screen.getByText('Ready · 1 / 3 steps')).toBeTruthy()
  expect(screen.getByText('Next: make a chart (to do)')).toBeTruthy()
  useUIStore.setState({ uiMode: 'expert' })
})
it('AA 44: a completed step with verified:false carries the chat line\'s words and tooltip', () => {
  const plan = { ...task, steps: [{ id: 'a', tool: 'set_component_attribute', status: 'completed', verified: false },
    { id: 'b', tool: 'solve_network', status: 'completed' }], next_step: null }
  useUIStore.setState({ uiMode: 'expert' })
  render(<AssistantResultCard result={{ _task: plan }} disabled={false} onRequest={vi.fn()} />)
  expect(screen.getAllByTestId('assistant-task-step').map(s => s.textContent)).toEqual([
    'set_component_attribute · done, not checked', 'solve_network · done'])
  expect(screen.getByTestId('assistant-task-step-unchecked').textContent?.toLowerCase()).toBe(ACTIVITY_STATUS_WORDS.unverified.toLowerCase())
  expect(screen.getByTestId('assistant-task-step-unchecked').getAttribute('title')).toBe(TOOL_OUTCOME_TITLES.unverified)
  cleanup()
  useUIStore.setState({ uiMode: 'guided' })
  render(<AssistantResultCard result={{ _task: plan }} disabled={false} onRequest={vi.fn()} />)
  expect(screen.getAllByTestId('assistant-task-step').map(s => s.textContent)).toEqual([
    'set_component_attribute · done, not checked', 'solve_network · done'])
  useUIStore.setState({ uiMode: 'expert' })
})
it('LC-02: names steps in words when given, shows the brief phase and says when steps are left out', () => {
  const plan = { ...task, steps: [{ id: 'a', tool: 'generate_report', status: 'failed' }], step_details_truncated: true,
    next_step: { id: 'a', tool: 'generate_report', status: 'failed' },
    brief: { objective: 'Size the battery', phase: { card: 'capacity', index: 1, of: 2 } } }
  render(<AssistantResultCard result={{ _task: plan }} disabled={false} onRequest={vi.fn()}
    toolWords={(t) => t === 'generate_report' ? 'start writing the project report' : t} />)
  expect(screen.getByTestId('assistant-task-step').textContent).toBe('start writing the project report · failed')
  expect(screen.getByTestId('assistant-task-phase').textContent).toBe('Size the battery · phase 1 of 2: Capacity expansion')
  expect(screen.getByText('Some steps are not listed.')).toBeTruthy()
  expect(screen.queryByTestId('assistant-task-applied')).toBeNull()
})
it('LC-02: names the brief phase by its results card label, hand-off included', () => {
  const plan = (card: string) => ({ ...task, brief: { objective: 'Size the battery', phase: { card, index: 4, of: 4 } } })
  const { rerender } = render(<AssistantResultCard result={{ _task: plan('hand-off') }} disabled={false} onRequest={vi.fn()} />)
  expect(screen.getByTestId('assistant-task-phase').textContent).toBe('Size the battery · phase 4 of 4: Hand-off')
  rerender(<AssistantResultCard result={{ _task: plan('grid') }} disabled={false} onRequest={vi.fn()} />)
  expect(screen.getByTestId('assistant-task-phase').textContent).toBe('Size the battery · phase 4 of 4: AC power flow & grid')
})

it('SC-07 S5a (R4): Checking… from the click until the turn ends, never a success word', () => {
  const onRequest = vi.fn()
  const result = { [SCENE_UNKNOWN_KEY]: true }
  const { rerender } = render(<AssistantResultCard result={result} disabled={false} onRequest={onRequest} />)
  const button = () => screen.getByTestId('scene-unknown-check-button') as HTMLButtonElement
  expect(button().textContent).toBe('Check the 3D site')
  fireEvent.click(button())
  expect(onRequest.mock.calls[0][0]).toMatch(/site_scene_read/)
  expect(onRequest.mock.calls[0][0]).toMatch(/Do not apply it again/)
  expect(onRequest.mock.calls[0][1]).toBe('Check the 3D site')  // the bubble's words; the prompt stays in Details
  expect(button().textContent).toBe('Checking…')
  // aria-disabled, not disabled: a disabled button would drop keyboard focus (issue 07).
  expect(button().getAttribute('aria-disabled')).toBe('true')
  fireEvent.click(button())
  expect(onRequest).toHaveBeenCalledTimes(1)
  rerender(<AssistantResultCard result={result} disabled onRequest={onRequest} />)  // the turn runs
  expect(button().textContent).toBe('Checking…')
  rerender(<AssistantResultCard result={result} disabled={false} onRequest={onRequest} />)  // it ended
  expect(button().textContent).toBe('Check the 3D site')
  expect(screen.getByTestId('scene-unknown-check').textContent).not.toMatch(/Applied|Done|Found/)
})
it('SC-07 S5a (R4): a check that never started a turn does not leave Checking… up', () => {
  vi.useFakeTimers()
  try {
    render(<AssistantResultCard result={{ [SCENE_UNKNOWN_KEY]: true }} disabled={false} onRequest={vi.fn()} />)
    fireEvent.click(screen.getByTestId('scene-unknown-check-button'))
    expect(screen.getByTestId('scene-unknown-check-button').textContent).toBe('Checking…')
    act(() => { vi.advanceTimersByTime(CHECK_START_MS + 1) })
    expect(screen.getByTestId('scene-unknown-check-button').textContent).toBe('Check the 3D site')
  } finally {
    vi.useRealTimers()
  }
})
it('live-voice 16: a step whose job was stopped reads stopped, not failed, and the plan stays resumable', () => {
  const plan = { ...task, status: 'ready', completed_steps: 1, total_steps: 2,
    steps: [{ id: 'cap', tool: 'set_component_attribute', status: 'completed' },
      { id: 'run', tool: 'run_simulation', status: 'cancelled' }],
    next_step: { id: 'run', tool: 'run_simulation', status: 'cancelled' } }
  useUIStore.setState({ uiMode: 'guided' })
  render(<AssistantResultCard result={{ _task: plan }} disabled={false} onRequest={vi.fn()}
    toolWords={(t) => t === 'run_simulation' ? 'solve the model' : t} />)
  const steps = screen.getAllByTestId('assistant-task-step')
  expect(steps.map(s => [s.dataset.status, s.textContent])).toEqual([
    ['completed', 'set_component_attribute · done'], ['cancelled', 'solve the model · stopped']])
  expect(screen.getByText('Next: solve the model (stopped)')).toBeTruthy()
  expect(screen.queryByText(/failed/)).toBeNull()
  expect(screen.getByText('Resume task')).toBeTruthy()
  cleanup()
  useUIStore.setState({ uiMode: 'expert' })
  render(<AssistantResultCard result={{ _task: plan }} disabled={false} onRequest={vi.fn()} />)
  expect(screen.getByTestId('assistant-task-next').textContent).toBe('Next: run_simulation (stopped)')
  expect(screen.queryByText(/cancelled/)).toBeNull()
  expect(screen.getAllByTestId('assistant-task-step')[1].textContent).toBe('run_simulation · stopped')
})

it('issue 07: "Check the 3D site" keeps keyboard focus after the click', () => {
  render(<AssistantResultCard result={{ [SCENE_UNKNOWN_KEY]: true }} disabled={false} onRequest={vi.fn()} />)
  const button = screen.getByTestId('scene-unknown-check-button')
  button.focus()
  fireEvent.click(button)
  expect(document.activeElement).toBe(button)
})

it('issue 07: focus survives the turn starting (disabled flips true while the button is focused)', () => {
  const onRequest = vi.fn()
  const result = { [SCENE_UNKNOWN_KEY]: true }
  const { rerender } = render(<AssistantResultCard result={result} disabled={false} onRequest={onRequest} />)
  const button = screen.getByTestId('scene-unknown-check-button')
  button.focus()
  rerender(<AssistantResultCard result={result} disabled onRequest={onRequest} />)
  expect(document.activeElement).toBe(button)
  expect(button.getAttribute('aria-disabled')).toBe('true')
  fireEvent.click(button)
  expect(onRequest).not.toHaveBeenCalled()
})

it('issue 07: the button looks dimmed while the turn runs (aria-disabled styling)', () => {
  render(<AssistantResultCard result={{ [SCENE_UNKNOWN_KEY]: true }} disabled onRequest={vi.fn()} />)
  const button = screen.getByTestId('scene-unknown-check-button')
  expect(button.getAttribute('aria-disabled')).toBe('true')
  expect(button.className).toContain('aria-disabled:opacity-40')
})
it('shows plain labels for task requests and hides the task id in Guided (RAW-NAMES-1)', () => {
  useUIStore.setState({ uiMode: 'guided' })
  const onRequest = vi.fn()
  render(<AssistantResultCard result={{ _task: task }} disabled={false} onRequest={onRequest} />)
  expect(screen.queryByText('Task ID')).toBeNull()
  fireEvent.click(screen.getByText('Resume task'))
  expect(onRequest.mock.calls[0][1]).toBe('Resume the task')
  fireEvent.click(screen.getByText('Cancel task'))
  expect(onRequest.mock.calls[1][1]).toBe('Cancel the task')
  useUIStore.setState({ uiMode: 'expert' })
})
