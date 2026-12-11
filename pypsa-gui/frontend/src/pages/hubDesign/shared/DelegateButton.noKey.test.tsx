// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { describe, expect, it, vi } from 'vitest'
import { render, screen } from '@testing-library/react'

vi.mock('../../../hooks/useChatProfiles', () => ({ useChatReadiness: () => ({ ready: false }) }))

import { DelegateButton } from './CardShell'

describe('DelegateButton without an assistant key (coherence 07)', () => {
  it('stays, disabled, by default', () => {
    render(<DelegateButton testId="b" text="t" />)
    expect((screen.getByTestId('b') as HTMLButtonElement).disabled).toBe(true)
  })

  it('is not drawn at all when hideWithoutAssistant is set', () => {
    render(<DelegateButton testId="b" text="t" hideWithoutAssistant />)
    expect(screen.queryByTestId('b')).toBeNull()
  })
})
