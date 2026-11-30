// Run progress slice 6, PR B: the estimate under the status tools' row (UX 36 GO 6).
import { describe, expect, it } from 'vitest'
import { render, screen } from '@testing-library/react'
import { RunEstimateLine, estimateLines } from './RunEstimateLine'

const known = (words: string) => ({
  state: 'known', seconds: 312.4, samples: 3, run_ids: ['run-7f3a', 'run-91bc', 'run-02de'],
  basis: 'Based on your last 3 runs of this project.', words,
})
const unknown = {
  state: 'unknown', seconds: null, samples: 1, run_ids: ['run-7f3a'], basis: null,
  words: 'No estimate yet: fewer than two finished runs of this project with these settings.',
}

describe('estimateLines', () => {
  it('wait_for_job: the words, then the basis, as sentences', () => {
    expect(estimateLines('wait_for_job', { estimate: known('Waiting in the queue at position 2. A run like this usually takes about 5 min.') }))
      .toEqual(['Waiting in the queue at position 2. A run like this usually takes about 5 min. Based on your last 3 runs of this project.'])
    expect(estimateLines('wait_for_job', { estimate: known('about 5 min left') }))
      .toEqual(['About 5 min left. Based on your last 3 runs of this project.'])
  })

  it('a queue chain joined with ";" reaches the row as two sentences', () => {
    expect(estimateLines('wait_for_job', { estimate: { ...known('2 runs ahead of yours; each takes about 4 min'),
      basis: 'Based on your last 3 runs of this project.' } }))
      .toEqual(['2 runs ahead of yours. Each takes about 4 min. Based on your last 3 runs of this project.'])
    expect(estimateLines('wait_for_job', { estimate: { ...known('Waiting in the queue at position 2. A run like this usually takes about 5 min.'),
      basis: 'Based on your last 3 runs; 2 ahead of yours' } }))
      .toEqual(['Waiting in the queue at position 2. A run like this usually takes about 5 min. Based on your last 3 runs. 2 ahead of yours.'])
  })

  it('unknown says why, with no basis', () => {
    expect(estimateLines('wait_for_job', { estimate: unknown })).toEqual([unknown.words])
  })

  it('solve_queue_list: one line per job with an estimate, led by its run's name; ended and other projects\' runs show none', () => {
    const jobs = [
      { id: 'j1', kind: 'campus', estimate: known('under a minute left') },
      { id: 'j2', estimate: { state: 'not_applicable', seconds: null, samples: 0, run_ids: [], basis: null, words: 'Run ended.' } },
      { id: 'j3', estimate: unknown },
      { id: 'j4' },
    ]
    expect(estimateLines('solve_queue_list', { jobs })).toEqual([
      'Campus study: Under a minute left. Based on your last 3 runs of this project.', `Optimisation: ${unknown.words}`,
    ])
  })

  it('other tools and odd results show nothing', () => {
    expect(estimateLines('solve_queue_abort', { estimate: known('about 5 min left') })).toEqual([])
    expect(estimateLines('wait_for_job', null)).toEqual([])
    expect(estimateLines('wait_for_job', { estimate: { state: 'known', words: 42 } })).toEqual([])
    expect(estimateLines('solve_queue_list', { jobs: 'x' })).toEqual([])
  })
})

describe('RunEstimateLine', () => {
  it('shows no run id and no seconds, muted', () => {
    render(<RunEstimateLine toolName="wait_for_job" result={{ estimate: known('about 5 min left') }} />)
    const line = screen.getByTestId('chat-tool-estimate')
    expect(line.textContent).toBe('About 5 min left. Based on your last 3 runs of this project.')
    expect(line.textContent).not.toMatch(/run-|312/)
    expect(line.className).toContain('text-muted')
    expect(line.getAttribute('aria-live')).toBeNull()
  })

  it('renders nothing without an estimate', () => {
    const { container } = render(<RunEstimateLine toolName="wait_for_job" result={{ job: {} }} />)
    expect(container.innerHTML).toBe('')
  })
})
