// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { fireEvent, render, screen } from '@testing-library/react'
import { beforeEach, expect, it, vi } from 'vitest'
import { useUIStore } from '../store/uiStore'
import { CampusFollowBlock, CampusFollowTile, isCampusFileRefusal } from './CampusFollowLines'

const line = (n: number, check: boolean) => ({ kind: check ? 'kept' : 'updated', check, text: `${check ? 'Check' : 'Updated'} ${n}` })
const lines = [1, 2, 3, 4].map(n => line(n, true)).concat([1, 2, 3].map(n => line(n, false)))

beforeEach(() => { useUIStore.setState({ uiMode: 'expert' }) })

it('shows nothing for a run without lines', () => {
  const { container } = render(<><CampusFollowBlock lines={[]} /><CampusFollowBlock /><CampusFollowTile lines={[]} /></>)
  expect(container.textContent).toBe('')
})

it('lists the lines as given, five at first, the ones to check in the warning colour', () => {
  render(<CampusFollowBlock lines={lines} />)
  expect(screen.getAllByRole('listitem').map(l => l.textContent)).toEqual(['Check 1', 'Check 2', 'Check 3', 'Check 4', 'Updated 1'])
  expect(screen.getByText('Check 1').className).toBe('text-warn')
  expect(screen.getByText('Updated 1').className).toBe('text-muted')
  const fold = screen.getByRole('button', { name: '(2 more) Show all' })
  expect(fold.getAttribute('aria-expanded')).toBe('false')
  fireEvent.click(fold)
  expect(screen.getAllByRole('listitem')).toHaveLength(7)
  fireEvent.click(screen.getByRole('button', { name: 'Show fewer' }))
  expect(screen.getAllByRole('listitem')).toHaveLength(5)
})

it('links to the campus file block only when a line needs a check', () => {
  const requestPanelSection = vi.fn()
  const setSlidePanel = vi.fn()
  useUIStore.setState({ requestPanelSection, setSlidePanel } as never)
  const { rerender } = render(<CampusFollowBlock lines={[line(1, false)]} />)
  expect(screen.queryByTestId('campus-follow-link')).toBeNull()
  rerender(<CampusFollowBlock lines={lines} />)
  fireEvent.click(screen.getByTestId('campus-follow-link'))
  expect(setSlidePanel).toHaveBeenCalledWith('campusElectrical')
  expect(requestPanelSection).toHaveBeenCalledWith('campusElectrical', 'campus_file')
})

it('the tile lists two lines to check and counts the rest', () => {
  const { rerender } = render(<CampusFollowTile lines={lines} />)
  expect(screen.getAllByRole('listitem').map(l => l.textContent)).toEqual(['Check 1', 'Check 2'])
  expect(screen.getByText('3 values updated from the latest solve.')).toBeTruthy()
  expect(screen.queryByTestId('campus-follow-link')).toBeNull()
  fireEvent.click(screen.getByRole('button', { name: '(2 more) Show all' }))
  expect(screen.getAllByRole('listitem')).toHaveLength(4)
  rerender(<CampusFollowTile lines={[line(1, false)]} />)
  expect(screen.queryByRole('listitem')).toBeNull()
  expect(screen.getByText('1 value updated from the latest solve.')).toBeTruthy()
})

it('the tile counts each value of a line, and what went apart from them', () => {
  const removed = { kind: 'removed', check: false, text: 'Removed 1' }
  const { rerender } = render(<CampusFollowTile lines={[{ ...line(1, false), values: 3 }, line(2, false), removed]} />)
  expect(screen.getByText('4 values updated from the latest solve, 1 element removed.')).toBeTruthy()
  rerender(<CampusFollowTile lines={[removed, { ...removed, text: 'Removed 2' }]} />)
  expect(screen.getByText('2 elements removed after the latest solve.')).toBeTruthy()
})

it('knows the refusal, also inside a failed run’s sentence', () => {
  expect(isCampusFileRefusal('The last run failed: The grid checks did not run. The latest solve built “g”.')).toBe(true)
  expect(isCampusFileRefusal('The last run failed: no solution')).toBe(false)
  expect(isCampusFileRefusal(null)).toBe(false)
})

it('one line over the cap reads (1 more), in the block and on the tile', () => {
  render(<CampusFollowBlock lines={lines.slice(0, 6)} />)
  expect(screen.getByRole('button', { name: '(1 more) Show all' })).toBeTruthy()
  render(<CampusFollowTile lines={lines.slice(1)} />)
  expect(screen.getAllByRole('button', { name: '(1 more) Show all' })).toHaveLength(2)
})

it('at the cap there is nothing to unfold', () => {
  render(<><CampusFollowBlock lines={lines.slice(0, 5)} /><CampusFollowTile lines={lines.slice(2, 4)} /></>)
  expect(screen.queryByRole('button', { name: /Show all/ })).toBeNull()
})
