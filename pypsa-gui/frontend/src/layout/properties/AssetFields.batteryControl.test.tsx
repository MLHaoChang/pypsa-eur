// BATTERY-RELIEF-2: the statement of a battery's automatic control, on a storage unit and on a store.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { useState } from 'react'
import fixture from '../../test/fixtures/assetSchema.json'
import type { AssetSchema } from '../../api/assetSchema'
import { networkApi } from '../../api/network'
import { storedNames } from '../../catalogue/ConnectionsInput'
import { useProjectFlow } from '../../hooks/useProjectFlow'
import { AssetFieldsEdit } from './AssetFields'
import type { FS } from './cardKit'

vi.mock('../../hooks/useProjectFlow', async orig => ({ ...await orig<object>(), useProjectFlow: vi.fn() }))

const NEEDED = 'Needed before the battery counts at the grid connection:'
let form: FS = {}

function flow(links: string[] | undefined, isPending = false) {
  vi.mocked(useProjectFlow).mockReturnValue({ isPending, isError: false,
    section: () => links && { connection_limit: { mw: 60, refusal: null, links } } } as never)
}

function Card({ component, start }: { component: string; start: FS }) {
  const [fs, setFs] = useState(start)
  form = fs
  return <AssetFieldsEdit schema={(fixture as Record<string, unknown>)[component] as AssetSchema} fs={fs} set={setFs}
    current={start} carriers={[]} buses={[]} />
}
const card = (start: FS = {}, component = 'StorageUnit') => render(
  <QueryClientProvider client={new QueryClient()}><Card component={component} start={{ name: 'bess', ...start }} /></QueryClientProvider>)

beforeEach(() => {
  flow(['tie', 'tie_2'])
  vi.spyOn(networkApi, 'getLinks').mockResolvedValue([{ name: 'tie' }, { name: 'tie_2' }, { name: 'feeder' }] as never)
})
afterEach(() => { cleanup(); vi.restoreAllMocks() })

describe("a battery's automatic control", () => {
  it.each(['StorageUnit', 'Store'])('asks for the rest only once it starts automatically: %s', async component => {
    card({}, component)
    const control = screen.getByTestId('asset-enum-relief_control').querySelector('select')!
    expect(control.value).toBe('')
    expect(control.options[0].text).toBe('Not stated')
    expect(screen.queryByTestId('asset-connections-relief_protects')).toBeNull()
    expect(screen.queryByText(NEEDED)).toBeNull()
    await userEvent.selectOptions(control, 'automatic')
    expect(screen.getByTestId('asset-connections-relief_protects')).toBeTruthy()
    expect(screen.getAllByText(NEEDED)).toHaveLength(1)
    expect(screen.getAllByText('Needed')).toHaveLength(3)
    await userEvent.selectOptions(control, 'none')
    expect(screen.queryByText(NEEDED)).toBeNull()
  })

  it('stops asking for what is entered', () => {
    card({ relief_control: 'automatic', relief_protects: '["tie"]', relief_response_s: '1' })
    expect(screen.getByText(NEEDED)).toBeTruthy()
    expect(screen.getAllByText('Needed')).toHaveLength(1)
    cleanup()
    card({ relief_control: 'automatic', relief_protects: '["tie"]', relief_response_s: '1', relief_failure_on_demand: '0' })
    expect(screen.queryByText(NEEDED)).toBeNull()
    expect(screen.queryByText('Needed')).toBeNull()
  })

  it('stores the ticked connections as a sorted list, and none as empty', async () => {
    card({ relief_control: 'automatic' })
    await userEvent.click(screen.getByRole('checkbox', { name: 'tie_2' }))
    await userEvent.click(screen.getByRole('checkbox', { name: 'tie' }))
    expect(form.relief_protects).toBe('["tie","tie_2"]')
    expect(screen.queryByRole('checkbox', { name: 'feeder' })).toBeNull()
    await userEvent.click(screen.getByRole('checkbox', { name: 'tie' }))
    await userEvent.click(screen.getByRole('checkbox', { name: 'tie_2' }))
    expect(form.relief_protects).toBe('')
  })

  it('offers every link where the app finds no grid connection', async () => {
    flow([])
    card({ relief_control: 'automatic' })
    expect(await screen.findByRole('checkbox', { name: 'feeder' })).toBeTruthy()
  })

  it('keeps a connection that has gone, and says so, until it is taken out', async () => {
    card({ relief_control: 'automatic', relief_protects: '["old","tie"]' })
    const gone = screen.getByRole('checkbox', { name: /^old/ })
    expect(screen.getByText('no grid connection of this site: untick it')).toBeTruthy()
    await userEvent.click(gone)
    expect(form.relief_protects).toBe('["tie"]')
  })

  it('flags nothing while the connections are still being read', () => {
    flow(undefined, true)
    card({ relief_control: 'automatic', relief_protects: '["tie"]' })
    expect((screen.getByRole('checkbox', { name: 'tie' }) as HTMLInputElement).checked).toBe(true)
    expect(screen.queryByText(/no grid connection of this site/)).toBeNull()
  })

  it.each([[undefined, []], ['', []], ['nonsense', []], ['{"a":1}', []], ['["a",3]', ['a']]])('reads %j as %j', (text, names) => {
    expect(storedNames(text)).toEqual(names)
  })
})
