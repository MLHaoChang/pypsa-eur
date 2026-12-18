import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import type { UpdateEntry } from '../../../api/types'
import LibraryUpdateNotice from './LibraryUpdateNotice'

const hash = (c: string) => c.repeat(64)
const entry: UpdateEntry = {
  slot: 'contract', contract_id: 'c1',
  pinned: { kind: 'contract', id: 'my-ppa', version: 1, hash: hash('a') },
  latest: { kind: 'contract', id: 'my-ppa', version: 2, hash: hash('b') },
  changes: [
    { key: 'price', old: 60, new: 65, present_old: true, present_new: true },
    { key: 'tenor_years', old: 15, new: 20, present_old: true, present_new: true },
  ],
}
const cur = { type: 'ppa', kind: 'pay_as_produced', price: 60, tenor_years: 12 }

describe('LibraryUpdateNotice', () => {
  it('shows the chip, its key, the changes before the click and marks an edited field kept', () => {
    render(<LibraryUpdateNotice entry={entry} current={cur} onUpdate={vi.fn()} />)
    expect(screen.getByTestId('library-update-chip').textContent).toBe('Update available')
    expect(screen.getByTestId('library-update-key').textContent).toMatch(/newer version/)
    const items = screen.getAllByRole('listitem').map(li => li.textContent)
    expect(items[0]).toMatch(/: 60 → 65$/)
    expect(items[1]).toMatch(/: stays 12 \(kept: you changed this\) · Library 15 → 20$/)
    expect(screen.getByTestId('library-update-chip').parentElement?.textContent).toMatch(/“my-ppa”\. This project keeps version 1\./)
    expect(screen.getByRole('button', { name: 'Update to version 2' })).toBeTruthy()
  })
  it('the click calls the update once and shows a refusal in words', async () => {
    const onUpdate = vi.fn().mockResolvedValue('This item changed since the list was read.')
    render(<LibraryUpdateNotice entry={entry} current={cur} onUpdate={onUpdate} />)
    fireEvent.click(screen.getByRole('button', { name: 'Update to version 2' }))
    await waitFor(() => expect(screen.getByTestId('library-update-note').textContent).toMatch(/changed since/))
    expect(onUpdate).toHaveBeenCalledTimes(1)
    expect(onUpdate).toHaveBeenCalledWith(entry)
  })
  it('has no button when nothing would change, and a disabled one with its reason while the form has edits', () => {
    const { rerender } = render(<LibraryUpdateNotice entry={entry}
      current={{ ...cur, price: 70, tenor_years: 12 }} onUpdate={vi.fn()} />)
    expect(screen.queryByRole('button')).toBeNull()
    expect(screen.getByText(/nothing to update/)).toBeTruthy()
    rerender(<LibraryUpdateNotice entry={entry} current={cur} blocked="Save or discard the changes first, then update." onUpdate={vi.fn()} />)
    expect((screen.getByRole('button', { name: 'Update to version 2' }) as HTMLButtonElement).disabled).toBe(true)
    expect(screen.getByText(/Save or discard/)).toBeTruthy()
  })
})
