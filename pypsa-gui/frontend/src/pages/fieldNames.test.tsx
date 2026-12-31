import { afterEach, expect, it, vi } from 'vitest'
import { cleanup, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import type { ReactElement } from 'react'
import { expectAllFieldsNamed } from '../test-utils/accessibleName'
import { setAuthEnabled } from '../auth/config'
import VintagePeriodBoundsModal from '../components/VintagePeriodBoundsModal'
import CapacityBoundsEditor from './CapacityBoundsEditor'
import { ProfileStudioView } from './ProfileStudioSection'
import LocalSettings from './LocalSettings'

vi.mock('../api/network', async orig => {
  const real = await orig<typeof import('../api/network')>()
  const empty = async () => []
  return { ...real, networkApi: {
    ...real.networkApi, getGenerators: empty, getLinks: empty, getLines: empty, getTransformers: empty,
    getStorageUnits: async () => ['battery 1', 'battery 2'].map(name => ({ name, p_nom_extendable: true })),
    getStores: empty, listVintageBounds: async () => ({ bounds: {} }),
    getInvestmentPeriods: async () => ({ periods: [2030, 2040] }),
  } }
})
vi.mock('../api/profiles', async orig => ({
  ...(await orig<typeof import('../api/profiles')>()),
  profilesApi: {
    presets: async () => [], pending: async () => ({
      pending: ['a', 'b'].map(job_id => ({ job_id, technology: 'wind', weather_year: 2023, points: ['generator'] })),
      jobs: [], keep: 10,
    }),
  },
}))
vi.mock('../api/localSettings', async orig => ({
  ...(await orig<typeof import('../api/localSettings')>()),
  fetchLocalSettings: async () => ({ key_set: false, log_path: 'log', projects_root: 'projects' }),
}))
vi.mock('../api/llmSettings', async orig => ({
  ...(await orig<typeof import('../api/llmSettings')>()), fetchLLMSettingsOrNull: async () => null,
}))

afterEach(cleanup)

function show(page: ReactElement) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(<QueryClientProvider client={client}>{page}</QueryClientProvider>)
}

function checkFields() {
  expectAllFieldsNamed(document.body)
  const names = [...document.querySelectorAll('input, select, textarea')].map(el =>
    el.getAttribute('aria-label') ?? document.getElementById(el.getAttribute('aria-labelledby') ?? '')?.textContent,
  )
  expect(new Set(names).size).toBe(names.length)
}

it('names both power limits by asset', async () => {
  show(<CapacityBoundsEditor />)
  await screen.findByText('battery 2')
  checkFields()
  for (const asset of ['battery 1', 'battery 2']) {
    for (const head of ['Min', 'Max']) expect(screen.getByLabelText(head + ', ' + asset + ', Storage units')).toBeTruthy()
  }
})

it('names both energy limits by year and unit', async () => {
  show(<VintagePeriodBoundsModal componentClass="Store" name="tank" onClose={vi.fn()} />)
  await screen.findByText('2040')
  checkFields()
  for (const year of [2030, 2040]) {
    for (const head of ['Min', 'Max']) expect(screen.getByLabelText(head + ' (MWh), ' + year)).toBeTruthy()
  }
})

it('distinguishes pending generators and names the expert override editor', async () => {
  show(<ProfileStudioView name="Demo" />)
  expect(await screen.findAllByTestId('apply-component')).toHaveLength(2)
  await userEvent.click(screen.getByTestId('expert-toggle'))
  checkFields()
  expect(screen.getByLabelText(/parameter overrides/i)).toBe(screen.getByTestId('overrides-input'))
  expect(screen.getByLabelText('Weather year')).toBe(screen.getByTestId('year-input'))
})

it('links the desktop password input to its visible heading', async () => {
  setAuthEnabled(false)
  show(<LocalSettings />)
  await screen.findByText('Anthropic API key')
  checkFields()
  expect(screen.getByLabelText('Anthropic API key').getAttribute('type')).toBe('password')
})
