// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { fireEvent, render, screen } from '@testing-library/react'
import { expect, it, vi } from 'vitest'
import { GuidedStep } from './GuidedStep'
import { useLookedAt, useLookedAtStore } from './lookedAt'

it('uses one heading and one main action while keeping previous and next independent', () => {
  const back = vi.fn()
  const next = vi.fn()
  render(<GuidedStep title="Example step" onBack={back} onNext={next}>
    <label>Example value <input /></label>
  </GuidedStep>)
  expect(screen.getAllByRole('heading', { level: 1 })).toHaveLength(1)
  expect(screen.getAllByRole('button', { name: 'Next' })).toHaveLength(1)
  fireEvent.click(screen.getByRole('button', { name: 'Back' }))
  expect(back).toHaveBeenCalledTimes(1)
  expect(next).not.toHaveBeenCalled()
  fireEvent.click(screen.getByRole('button', { name: 'Next' }))
  expect(next).toHaveBeenCalledTimes(1)
})

it('records a readable step that was opened and retains its visit across a mode change', () => {
  function Example({ readable }: { readable: boolean }) {
    useLookedAt('Example scope', 'place', readable)
    return <GuidedStep title="Example step" onNext={() => {}}>Example value</GuidedStep>
  }
  const shown = render(<Example readable={false} />)
  const visits = () => useLookedAtStore.getState().visits['Example scope']
  expect(visits()?.place).toBeUndefined()
  shown.rerender(<Example readable />)
  expect(visits()?.place).toBe(true)
  expect(visits()?.years).toBeUndefined()
  shown.rerender(<Example readable={false} />)
  expect(visits()?.place).toBeUndefined()
  shown.rerender(<Example readable />)
  shown.unmount()
  expect(visits()?.place).toBe(true)
  expect(useLookedAtStore.getState().visits['Another example scope']).toBeUndefined()
})
