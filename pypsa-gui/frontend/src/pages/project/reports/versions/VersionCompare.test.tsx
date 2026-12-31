// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'
import { getVersionDiff, type VersionDiff } from '../../../../api/reports'
import { projectId, reportId } from '../view/reportFixtures'
import { VersionCompare } from './VersionCompare'

vi.mock('../../../../api/reports', { spy: true })

function mount(a: number, b: number) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(<QueryClientProvider client={client}>
    <VersionCompare projectId={projectId} reportId={reportId} a={a} b={b} />
  </QueryClientProvider>)
}

afterEach(() => {
  cleanup()
  vi.resetAllMocks()
})

it('names each section change and does not send a diff for the same version twice', async () => {
  vi.mocked(getVersionDiff).mockImplementation(async (_project, _report, a, b) => ({
    a, b, sections: (['unchanged', 'changed', 'added', 'removed'] as const).map(change => ({
      section_id: change, heading: `Example ${change} section`, change,
      source_a: 'code', source_b: 'user_edit', pending_instruction: null, comments: [],
    })),
  }))
  mount(1, 3)
  const table = await screen.findByRole('table', { name: 'Section changes' })
  for (const status of ['Unchanged', 'Changed', 'Added', 'Removed']) expect(within(table).getByText(status)).toBeTruthy()
  const changed = within(table).getByRole('row', { name: /Example changed section/ })
  expect(within(changed).getByText('From the calculation')).toBeTruthy()
  expect(within(changed).getByText('Edited by you')).toBeTruthy()
  expect(getVersionDiff).toHaveBeenCalledWith(projectId, reportId, 1, 3)
  fireEvent.change(screen.getByLabelText('Compare from'), { target: { value: '3' } })
  expect(screen.getByText('Choose two different versions.')).toBeTruthy()
  expect(getVersionDiff).toHaveBeenCalledTimes(1)
  fireEvent.change(screen.getByLabelText('Compare with'), { target: { value: '2' } })
  expect(await screen.findByRole('table', { name: 'Section changes' })).toBeTruthy()
  expect(getVersionDiff).toHaveBeenLastCalledWith(projectId, reportId, 3, 2)
})

it('keeps version controls absent when there is only one version', () => {
  mount(1, 1)
  expect(screen.getByText('This report has only one version.')).toBeTruthy()
  expect(screen.queryByRole('combobox')).toBeNull()
  expect(getVersionDiff).not.toHaveBeenCalled()
})

it('keeps a readable status for a section with an unfamiliar change', async () => {
  vi.mocked(getVersionDiff).mockResolvedValue({
    a: 1, b: 2, sections: [{
      section_id: 'example', heading: 'Example section', change: 'pending' as VersionDiff['sections'][number]['change'],
      source_a: 'code', source_b: 'llm', pending_instruction: null, comments: [],
    }],
  })
  mount(1, 2)
  expect(await screen.findByText('Example section')).toBeTruthy()
  expect(screen.getByText('Change not known')).toBeTruthy()
})
