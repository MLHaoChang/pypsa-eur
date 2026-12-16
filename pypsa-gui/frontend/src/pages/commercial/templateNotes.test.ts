import { describe, expect, it } from 'vitest'
import { draftFieldWords, draftTypeWords, templateNote } from './templateNotes'

describe('template notes', () => {
  it('words each note by its full code, never showing the code', () => {
    expect(templateNote('it_tenant_pays_bill_pass_through'))
      .toBe('The IT tenant pays the site the whole energy bill (pass-through power).')
    expect(templateNote('lease_of_another_party_site_keeps:lease1:Leasing GmbH'))
      .toBe('The site leases some assets from Leasing GmbH (contract lease1), so it keeps them.')
    expect(templateNote('site_keeps_stores_eaas_cannot_name:tank,tank2'))
      .toBe('The site keeps tank, tank2: an energy-as-a-service contract cannot name a store.')
    expect(templateNote('split_from_template:bill'))
      .toBe('The template splits energy bill (all items) itself; check it on the board.')
    expect(templateNote('draft_needs:ppa_draft:price')).toBeNull()   // asked in the draft list
    expect(templateNote('brand_new_code:x')).not.toMatch(/brand_new_code|_/)
  })

  it('words the draft contracts and their unpriced fields', () => {
    expect(draftTypeWords('eaas')).toBe('Energy-as-a-service contract')
    expect(draftFieldWords('fee_eur_per_year')).toBe('Service fee (EUR/yr)')
    expect(draftFieldWords('price')).toBe('Price (EUR/MWh)')
  })
})
