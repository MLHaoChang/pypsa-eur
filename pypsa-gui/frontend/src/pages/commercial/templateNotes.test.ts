import { describe, expect, it } from 'vitest'
import { draftFieldWords, draftTypeWords, templateNote } from './templateNotes'
import { CONTRACT_FIELDS } from '../results/investment/contractModel'
import { currencyLabel, TYPE_WORDS } from '../results/investment/contractWords'

describe('template notes', () => {
  it('words each note by its full code, never showing the code', () => {
    expect(templateNote('it_tenant_pays_bill_pass_through'))
      .toBe('The IT tenant pays the site the whole energy bill (pass-through power).')
    expect(templateNote('host_pays_connection'))
      .toBe('The site host provides the grid connection and pays its connection fees.')
    expect(templateNote('lease_of_another_party_site_keeps:lease1:Leasing GmbH'))
      .toBe('The site leases some assets from Leasing GmbH (contract lease1), so it keeps them.')
    expect(templateNote('site_keeps_stores_eaas_cannot_name:tank,tank2'))
      .toBe('The site keeps tank, tank2: an energy-as-a-service contract cannot name a store.')
    expect(templateNote('split_from_template:bill'))
      .toBe('The template splits energy bill (all items) itself: check it on the board.')
    expect(templateNote('several_sold_ppas_first_used:ppa1,ppa2'))
      .toBe('The site sells several PPAs (ppa1, ppa2): the buyer of the first one is the offtaker.')
    expect(templateNote('offtaker_is_default_external:retailer'))
      .toBe('The offtaker, retailer, is also a default outside party: tariff items paid to it become flows to the offtaker.')
    expect(templateNote('offtaker_is_default_external:tax_authority')).toMatch(/^The offtaker, tax authority,/)
    expect(templateNote('several_host_leases_first_used:lease1,lease2'))
      .toBe('The site takes several leases (lease1, lease2): the lessor of the first one is the site host.')
    expect(templateNote('host_is_default_external:tax_authority'))
      .toBe('The site host, tax authority, is also a default outside party: tariff items paid to it become flows to the site host.')
    expect(templateNote('sold_ppa_export_double_count:ppa1'))
      .toBe('The site sells PPA ppa1 physically and also earns the export price on the same energy, so it is paid twice. Settle the PPA as financial, or let it change dispatch, in Contracts & PPAs.')
    expect(templateNote('draft_needs:ppa_draft:price')).toBeNull()   // asked in the draft list
    expect(templateNote('brand_new_code:x')).not.toMatch(/brand_new_code|_/)
  })

  it('words the draft contracts and their unpriced fields', () => {
    // 7b's words for the same contract (UX: one contract, one name and unit form).
    expect(draftTypeWords('eaas')).toBe(TYPE_WORDS.eaas)
    expect(draftTypeWords('ppa')).toBe('PPA')
    expect(draftFieldWords('eaas', 'fee_eur_per_year')).toBe('fee (€ per year)')
    expect(draftFieldWords('ppa', 'price')).toBe('price (€ per MWh)')
    for (const [type, field] of [['ppa', 'price'], ['lease', 'annual_payment'],
      ['eaas', 'fee_eur_per_year'], ['dr', 'availability_eur_per_mw_year'],
      ['dr', 'activation_eur_per_mwh'], ['dr', 'contracted_mw']]) {
      const label = CONTRACT_FIELDS[type as keyof typeof CONTRACT_FIELDS].find(f => f.key === field)!.label
      expect(draftFieldWords(type, field)).toBe(currencyLabel(label, 'EUR'))
    }
  })
})
