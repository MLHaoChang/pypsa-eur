// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
//
// SPDX-License-Identifier: MIT
import { render, screen } from '@testing-library/react'
import { expect, it } from 'vitest'
import { LoopDrawing, timeWords } from './LoopDrawing'

it('says how far the draws are and how long they may take', () => {
  render(<LoopDrawing testId="d" drawing={{
    draws: 12_250, expected_draws: 32_000, limit_draws: 256_000, seconds_left: 45, seconds_left_at_most: 780,
  }} />)
  expect(screen.getByTestId('d').textContent).toBe(
    'Drawing outages for this plan: 12,250 draws so far. It will probably be decided at 32,000, in about 45 s. '
    + 'The most is 256,000, in about 13 min.')
})

it('promises no decision that no number of draws would bring', () => {
  render(<LoopDrawing testId="d" drawing={{
    draws: 500, expected_draws: null, limit_draws: 256_000, seconds_left: null, seconds_left_at_most: 60,
  }} />)
  expect(screen.getByTestId('d').textContent).toBe(
    'Drawing outages for this plan: 500 draws so far. The most is 256,000, in about 60 s.')
})

it('says so while outages too rare to draw are simulated on their own', () => {
  render(<LoopDrawing testId="d" drawing={{ rare_runs: true }} />)
  expect(screen.getByTestId('d').textContent).toBe('Now simulating the outages that are too rare to draw.')
})

it('shows nothing while no plan is being drawn', () => {
  render(<><LoopDrawing testId="a" drawing={null} /><LoopDrawing testId="b" /></>)
  expect(screen.queryByTestId('a')).toBeNull()
  expect(screen.queryByTestId('b')).toBeNull()
})

it.each([[0.2, '1 s'], [89, '89 s'], [90, '2 min'], [5340, '89 min'], [9000, '2.5 h']])('%s s reads %s', (s, words) => {
  expect(timeWords(s)).toBe(words)
})
