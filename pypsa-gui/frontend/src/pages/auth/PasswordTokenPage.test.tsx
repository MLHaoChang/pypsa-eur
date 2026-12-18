// accounts-onboarding 02 (GK B condition 4): a set-password link's token
// leaves the address bar as soon as the page has read it, and the page sends
// no Referer, so neither history nor another host ever sees it.
import { afterEach, expect, it, vi } from 'vitest'
import { cleanup, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom'

import { submitPasswordToken } from '../../auth/requests'
import PasswordTokenPage from './PasswordTokenPage'

vi.mock('../../auth/requests', () => ({ submitPasswordToken: vi.fn() }))

function Where() {
  const location = useLocation()
  return <output aria-label="where">{location.pathname + location.search}</output>
}

afterEach(() => {
  cleanup()
  vi.clearAllMocks()
})

function renderAt(url: string) {
  return render(
    <MemoryRouter initialEntries={[url]}>
      <Routes>
        <Route
          element={
            <>
              <PasswordTokenPage mode="set" subtitle="s" successMessage="ok" title="Set your password" />
              <Where />
            </>
          }
          path="/set-password"
        />
        <Route element={<Where />} path="/login" />
      </Routes>
    </MemoryRouter>,
  )
}

it('drops the token from the URL but still submits it', async () => {
  vi.mocked(submitPasswordToken).mockResolvedValue({ ok: true } as never)
  renderAt('/set-password?token=secret-abc&lang=de')

  expect(screen.getByLabelText('where').textContent).toBe('/set-password?lang=de')
  expect(document.head.querySelector('meta[name="referrer"]')?.getAttribute('content')).toBe('no-referrer')

  await userEvent.type(screen.getByLabelText('New password'), 'brand-new-pass-1')
  await userEvent.type(screen.getByLabelText('Confirm password'), 'brand-new-pass-1')
  await userEvent.click(screen.getByRole('button', { name: 'Save password' }))

  expect(submitPasswordToken).toHaveBeenCalledWith(expect.objectContaining({ token: 'secret-abc' }))
})

it('removes its no-referrer policy when it unmounts', () => {
  const { unmount } = renderAt('/set-password?token=t')
  unmount()
  expect(document.head.querySelector('meta[name="referrer"]')).toBeNull()
})
