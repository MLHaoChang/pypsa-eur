import { afterEach, expect, it } from 'vitest'
import { act, cleanup, render, screen, waitFor } from '@testing-library/react'
import { Toaster } from 'react-hot-toast'
import type { ImportSummary } from '../api/types'
import { showImportNotes } from './importNotes'

afterEach(cleanup)

const read = (...notes: string[]) => act(() => showImportNotes({ notes } as unknown as ImportSummary))

it('the message of an import goes when the next file is in', async () => {
  render(<Toaster toastOptions={{ removeDelay: 0 }} />)
  read('No voltage for 14 buses.')
  expect(await screen.findByText('No voltage for 14 buses.')).toBeTruthy()
  read()
  await waitFor(() => expect(screen.queryByText('No voltage for 14 buses.')).toBeNull())
})
