// The precision of a plan with on/off units (E1-30): 0.01 % with process units until somebody sets it.
import { useState } from 'react'
import { describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import type { SolverConfig } from '../api/types'
import { UnitCommitment } from './SolverSettings'

const draft = (over: Partial<SolverConfig> = {}) => ({ mip_gap: 0.01, mip_time_limit_s: 0, ...over }) as SolverConfig

describe('Solver settings: the MIP gap', () => {
  it('marks a typed gap as chosen, also the default itself', () => {
    const patch = vi.fn()
    render(<UnitCommitment draft={draft({ mip_gap: 0.02 })} patch={patch} />)
    fireEvent.change(screen.getByLabelText('MIP gap'), { target: { value: '0.01' } })
    expect(patch).toHaveBeenCalledWith({ mip_gap: 0.01, mip_gap_chosen: true })
  })

  it('offers the way back only once a gap is chosen', () => {
    const patch = vi.fn()
    const view = render(<UnitCommitment draft={draft()} patch={patch} />)
    expect(screen.queryByRole('button', { name: 'Use automatic' })).toBeNull()
    view.rerender(<UnitCommitment draft={draft({ mip_gap: 0.005, mip_gap_chosen: true })} patch={patch} />)
    fireEvent.click(screen.getByRole('button', { name: 'Use automatic' }))
    expect(patch).toHaveBeenCalledWith({ mip_gap: 0.01, mip_gap_chosen: false })
  })

  it('shows an untouched gap as automatic, and a set one as its number', () => {
    const patch = vi.fn()
    const view = render(<UnitCommitment draft={draft()} patch={patch} />)
    const field = () => screen.getByLabelText('MIP gap') as HTMLInputElement
    expect([field().value, field().placeholder]).toEqual(['', 'Automatic'])
    expect(screen.getByText('automatic: 0.01 or 0.1 % with process units, 1 % otherwise')).toBeTruthy()
    view.rerender(<UnitCommitment draft={draft({ mip_gap: 0.02 })} patch={patch} />)
    expect(field().value).toBe('0.02')
    fireEvent.change(field(), { target: { value: '' } })
    fireEvent.blur(field())
    expect(patch).toHaveBeenLastCalledWith({ mip_gap: 0.01, mip_gap_chosen: false })
  })

  it('takes 0.005 typed one character at a time, and a 0 or nothing back to automatic', async () => {
    const user = userEvent.setup()
    let now = draft()
    const Settings = () => {
      const [d, setD] = useState(now)
      now = d
      return <UnitCommitment draft={d} patch={p => setD(old => ({ ...old, ...p }))} />
    }
    render(<Settings />)
    const field = () => screen.getByLabelText('MIP gap') as HTMLInputElement
    // The values Chromium reports for 0, 0.0, 0.00: the test library drops a "0." on the way.
    await user.click(field())
    for (const value of ['0', '0.0', '0.00']) {
      fireEvent.change(field(), { target: { value } })
      expect([field().value, now.mip_gap_chosen]).toEqual([value, undefined])
    }
    fireEvent.change(field(), { target: { value: '0.005' } })
    expect([field().value, now.mip_gap, now.mip_gap_chosen]).toEqual(['0.005', 0.005, true])
    await user.tab()
    expect(field().value).toBe('0.005')
    for (const left of ['0', '']) {
      await user.clear(field())
      if (left) await user.type(field(), left)
      await user.tab()
      expect([field().value, now.mip_gap, now.mip_gap_chosen]).toEqual(['', 0.01, false])
      fireEvent.change(field(), { target: { value: '0.02' } })
    }
    await user.clear(field())
    await user.type(field(), '7')
    await user.tab()
    expect([field().value, now.mip_gap]).toEqual(['1', 1])
  })

  it('can turn real starts off, says what that means, and turns them back on', () => {
    const patch = vi.fn()
    const view = render(<UnitCommitment draft={draft({ process_uc: 'auto' })} patch={patch} />)
    const box = () => screen.getByRole('checkbox', { name: 'Plan process units with real starts and stops' })
    expect((box() as HTMLInputElement).checked).toBe(true)
    expect(screen.queryByTestId('process-units-relaxed')).toBeNull()
    fireEvent.click(box())
    expect(patch).toHaveBeenLastCalledWith({ process_uc: 'relaxed' })
    view.rerender(<UnitCommitment draft={draft({ process_uc: 'relaxed' })} patch={patch} />)
    expect(screen.getByTestId('process-units-relaxed').textContent).toMatch(/below its minimum load.*this switch has no effect: everything is then planned/)
    fireEvent.click(box())
    expect(patch).toHaveBeenLastCalledWith({ process_uc: 'auto' })
  })

  it('says how process units are planned', () => {
    render(<UnitCommitment draft={draft()} patch={vi.fn()} />)
    expect(screen.getByTestId('process-units-precision').textContent).toMatch(/are planned to 0\.01 %\s+\(0\.1 % for a site with a long time window and for the options a study ranks\)/)
    expect(screen.getByTestId('process-units-precision').textContent).toMatch(/up to an hour, and a study with several options several hours/)
    expect(screen.getByText(/1 hour for a plan with real starts and stops/)).toBeTruthy()
  })
})
