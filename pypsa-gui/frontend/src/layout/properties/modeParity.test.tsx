// Mode parity (expert-catalogue spec §10.1, EXPERT-GUIDED-1): for every shipped
// template, each asset's fields in Guided (the field drawer) and in Expert (the
// Properties panel) show the same plain name, unit, value and Assumed mark for
// every entry both show, and Expert never shows less than Guided.
// The templates, schemas and catalogue are the backend's own
// (`backend/smoke/template_parity_fixture.py`; its test fails when stale).
import { afterAll, beforeAll, describe, expect, it } from 'vitest'
import { cleanup, render } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import fixture from '../../test/fixtures/templateParity.generated.json'
import type { AssetSchema, ProvenanceEntry } from '../../api/assetSchema'
import type { Catalogue } from '../../catalogue/api'
import { CATALOGUE_KEY } from '../../catalogue/useCatalogue'
import { usePanelView } from '../../catalogue/panelStore'
import { useUIStore } from '../../store/uiStore'
import { seedForm } from '../../utils/assetForm'
import { AssetFieldsEdit, schemaFields } from './AssetFields'

type Asset = { component: string; name: string; values: Record<string, unknown> }
const CATALOGUE = fixture.catalogue as unknown as Catalogue
const SCHEMAS = fixture.schemas as unknown as Record<string, AssetSchema>
const TEMPLATES = fixture.templates as unknown as Record<string, Asset[]>

/** Each entry with a default other than the engine's is stamped as from a default pack, so
 *  the Assumed mark is compared too. */
function provenanceOf(component: string): Record<string, ProvenanceEntry> {
  const out: Record<string, ProvenanceEntry> = {}
  for (const e of CATALOGUE.entries) {
    if (e.scope !== component || !e.default || e.default.source === 'none') continue
    out[e.model_name] = { status: 'default', source: 'Generic', source_year: null, currency_year: null, range: null,
      illustrative: false }
  }
  return out
}

/** What one field row shows: its words (plain name, unit, chips) and its control's value. */
function rows(container: HTMLElement): Map<string, string> {
  const out = new Map<string, string>()
  for (const row of container.querySelectorAll<HTMLElement>('[data-testid^="param-"]')) {
    const id = row.dataset.testid!
    if (/-(assumed|refusal|warn|info|guide)$/.test(id) || !row.querySelector('input,select,textarea,label')) continue
    const controls = [...row.querySelectorAll<HTMLInputElement | HTMLSelectElement>('input,select,textarea')]
      .map(c => (c instanceof HTMLInputElement && c.type === 'checkbox' ? String(c.checked) : c.value))
    const assumed = row.querySelector('[data-testid$="-assumed"]') ? ' [Assumed]' : ''
    out.set(id, `${row.textContent?.replace(/\s+/g, ' ').trim()}${assumed} = ${controls.join(' | ')}`)
  }
  return out
}

function shown(asset: Asset, mode: 'guided' | 'expert'): Map<string, string> {
  useUIStore.setState({ uiMode: mode })
  const schema = SCHEMAS[asset.component]
  const fs = seedForm(schemaFields(schema), asset.values)
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity, enabled: false } } })
  qc.setQueryData(CATALOGUE_KEY, CATALOGUE)
  const { container } = render(
    <QueryClientProvider client={qc}>
      <div className="grid grid-cols-2">
        <AssetFieldsEdit schema={schema} fs={fs} set={() => {}} current={asset.values} carriers={[]} buses={[]}
          provenance={provenanceOf(asset.component)} />
      </div>
    </QueryClientProvider>)
  const out = rows(container)
  cleanup()
  return out
}

beforeAll(() => usePanelView.setState({ depth: 'basic', lens: 'all', reveal: null }))
afterAll(() => useUIStore.setState({ uiMode: 'expert' }))

describe('Guided and Expert show one entry the same way, for every template', () => {
  it('covers every shipped template', () => {
    expect(Object.keys(TEMPLATES).length).toBeGreaterThanOrEqual(9)
  })

  for (const [tid, assets] of Object.entries(TEMPLATES)) {
    it(tid, () => {
      let compared = 0
      for (const asset of assets) {
        const guided = shown(asset, 'guided')
        const expert = shown(asset, 'expert')
        for (const [id, words] of guided) {
          // Expert never shows less than Guided (Basic ⊇ Essentials).
          expect(expert.has(id), `${tid} ${asset.component} ${asset.name}: ${id} missing in Expert`).toBe(true)
          expect(expert.get(id), `${tid} ${asset.component} ${asset.name}: ${id}`).toBe(words)
          compared += 1
        }
      }

      expect(compared).toBeGreaterThan(0)
    })
  }
})
