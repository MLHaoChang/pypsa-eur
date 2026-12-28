// Every panel needs an edge: on the dark theme a panel with no border sits on the scrim unseen.
import { describe, expect, it, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { ConfirmDialog } from './ConfirmDialog'
import RescaleDialog from './RescaleDialog'
import VintagePeriodBoundsModal from './VintagePeriodBoundsModal'
import type { RescalePreview } from '../utils/rescale'

vi.mock('../api/network', () => ({
  networkApi: {
    getInvestmentPeriods: vi.fn().mockResolvedValue({ periods: [] }),
    listVintageBounds: vi.fn().mockResolvedValue({ bounds: {} }),
  },
}))

const panel = () => screen.getByRole('dialog').querySelector('[tabindex="-1"]')!.className.split(' ')
const bordered = ['border', 'border-border']

const preview: RescalePreview = {
  name: 'L1', old_length: 1, new_length: 2, old: { r: 1, x: 1, b: 1 }, new: { r: 2, x: 2, b: 2 },
  rel_change: 1, skipped_reason: null,
}

describe('dialog panel edge', () => {
  it('ConfirmDialog (the Dialog default)', () => {
    render(<ConfirmDialog open title="Delete?" message="m" confirmLabel="Delete"
      onConfirm={() => {}} onCancel={() => {}} />)
    expect(panel()).toEqual(expect.arrayContaining(bordered))
  })

  it('RescaleDialog', () => {
    render(<RescaleDialog previews={[preview]} blocked={[]} onAccept={() => {}} onDecline={() => {}} />)
    expect(panel()).toEqual(expect.arrayContaining(bordered))
  })

  it('VintagePeriodBoundsModal', () => {
    render(
      <QueryClientProvider client={new QueryClient()}>
        <VintagePeriodBoundsModal componentClass="Generator" name="G1" onClose={() => {}} />
      </QueryClientProvider>,
    )
    expect(panel()).toEqual(expect.arrayContaining(bordered))
  })
})
