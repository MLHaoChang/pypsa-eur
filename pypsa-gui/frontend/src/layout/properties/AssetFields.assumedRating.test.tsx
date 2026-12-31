// A rating that the importer assumed, because the file states no limit, says so on the card, in both forms.
import { afterEach, describe, expect, it } from 'vitest'
import { cleanup, render as plainRender, screen } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import type { ReactElement } from 'react'
import fixture from '../../test/fixtures/assetSchema.json'
import type { AssetSchema } from '../../api/assetSchema'
import { AssetFieldsEdit, assetReadoutItems } from './AssetFields'
import { ExpandedProps } from './cardKit'

const render = (ui: ReactElement) => plainRender(<QueryClientProvider client={new QueryClient()}>{ui}</QueryClientProvider>)
const schemaOf = (component: string) => (fixture as Record<string, unknown>)[component] as AssetSchema
const WORDS = 'the imported file states no limit'

afterEach(() => cleanup())

const edit = (component: string, asset: Record<string, unknown>, typed: string, key = 's_nom') => render(
  <AssetFieldsEdit schema={schemaOf(component)} fs={{ [key]: typed }} set={() => {}} current={asset} carriers={[]} buses={[]} />)

describe('an assumed rating', () => {
  it.each([['Line', 's_nom'], ['Transformer', 's_nom'], ['Generator', 'p_nom']])('is marked on a %s, in the form and the read-out', (component, key) => {
    const asset = { name: 'a', [key]: 1000, [`${key}_source`]: 'assumed' }
    edit(component, asset, '1000', key)
    expect(screen.getByTestId(`asset-rating-assumed-${key}`).textContent).toBe(`Assumed${WORDS}`)
    cleanup()
    render(<ExpandedProps items={assetReadoutItems(schemaOf(component), asset)} />)
    expect(screen.getByTestId(`asset-rating-assumed-${key}`).textContent).toBe('Assumed')
    expect(screen.getByTestId('row-note').textContent).toBe('The imported file states no limit.')
  })

  it.each(['60', '', '1000.5'])('loses the mark while the user types "%s"', typed => {
    edit('Line', { name: 'a', s_nom: 1000, s_nom_source: 'assumed' }, typed)
    expect(screen.queryByTestId('asset-rating-assumed-s_nom')).toBeNull()
  })

  it.each(['file', '', undefined, null])('is not claimed for a source of %s', source => {
    const asset = { name: 'a', s_nom: 1000, s_nom_source: source }
    edit('Line', asset, '1000')
    render(<ExpandedProps items={assetReadoutItems(schemaOf('Line'), asset)} />)
    expect(screen.queryByTestId('asset-rating-assumed-s_nom')).toBeNull()
    expect(screen.queryByText('The imported file states no limit.')).toBeNull()
  })

  it('marks the rating alone, not its bounds', () => {
    edit('Line', { name: 'a', s_nom: 1000, s_nom_min: 0, s_nom_extendable: true, s_nom_source: 'assumed' }, '1000')
    expect(document.querySelectorAll('[data-testid^="asset-rating-assumed-"]:not([data-testid$="-source"])')).toHaveLength(1)
  })
})
