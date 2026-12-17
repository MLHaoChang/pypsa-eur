// Words for what a party template's build returns (IC P3 WP3.2; site-commercial-ux
// 04 K6a, K6b): its notes, its draft contracts and their unpriced fields. Each note is
// keyed by its full code (`services.commercial.value_flow_templates` and
// `participants.carry_splits`); the code itself never shows.
import { externalWords } from './designerModel'
import { streamLabel } from './splitsModel'
import { CONTRACT_FIELDS } from '../results/investment/contractModel'
import { currencyLabel, TYPE_WORDS, UNKNOWN_TYPE } from '../results/investment/contractWords'

const list = (csv: string) => csv.split(',').join(', ')

/** A note's sentence, from its code and its `:`-separated arguments. */
const NOTE_WORDS: Record<string, (a: string[]) => string> = {
  no_site_side_assets: () =>
    'No asset sits on the site side of the grid connection, so the template gives nobody an asset.',
  several_btm_ppas_first_used: a =>
    `The site buys several behind-the-meter PPAs; the template used the first of ${list(a[0])}.`,
  developer_is_default_external: a =>
    `${a[0]} is also a default outside party: tariff items paid to it become flows to the developer.`,
  ppa_assets_not_on_site: a => `PPA ${a[0]} names assets that are not on the site: ${list(a[1])}.`,
  site_keeps_assets_developer_needs_eaas_or_lease: a =>
    `The site keeps ${list(a[0])}: a developer owning them needs an energy-as-a-service or lease contract.`,
  connection_costs_on_tenant: () => 'The tenant carries the grid connection\'s costs.',
  lease_assets_not_on_site: a => `Lease ${a[0]} names assets that are not on the site: ${list(a[1])}.`,
  dr_without_counterparty: a => `Demand response contract ${a[0]} names no counterparty.`,
  dr_counterparty_not_a_dso: a =>
    `Demand response contract ${a[0]} is with ${a[1]}, which is not a DSO.`,
  dr_needs_contracted_mw: a => `Demand response contract ${a[0]} needs its contracted capacity.`,
  dsr_not_enabled: a =>
    `Demand response is not switched on at ${list(a[0])}, so activation pays nothing there.`,
  assets_shared_by_members_owned_by_hub: a =>
    `Assets the members share stay with the hub: ${list(a[0])}.`,
  it_tenant_pays_bill_pass_through: () =>
    'The IT tenant pays the site the whole energy bill (pass-through power).',
  host_pays_connection: () =>
    'The site host provides the grid connection and pays its connection fees.',
  several_host_leases_first_used: a =>
    `The site takes several leases (${list(a[0])}): the lessor of the first one is the site host.`,
  host_is_default_external: a =>
    `The site host, ${externalWords(a[0])}, is also a default outside party: tariff items paid to it become flows to the site host.`,
  eaas_of_another_party_site_keeps: a =>
    `${a[1]} serves some of the site's assets under contract ${a[0]}, so the site keeps them.`,
  lease_of_another_party_site_keeps: a =>
    `The site leases some assets from ${a[1]} (contract ${a[0]}), so it keeps them.`,
  site_keeps_stores_eaas_cannot_name: a =>
    `The site keeps ${list(a[0])}: an energy-as-a-service contract cannot name a store.`,
  several_sold_ppas_first_used: a =>
    `The site sells several PPAs (${list(a[0])}): the buyer of the first one is the offtaker.`,
  offtaker_is_default_external: a =>
    `The offtaker, ${externalWords(a[0])}, is also a default outside party: tariff items paid to it become flows to the offtaker.`,
  sold_ppa_export_double_count: a =>
    `The site sells PPA ${a[0]} physically and also earns the export price on the same energy, so it is paid twice. Settle the PPA as financial, or let it change dispatch, in Contracts & PPAs.`,
  split_dropped: a =>
    `The saved split of ${streamLabel(a.join(':')).toLowerCase()} was dropped: one of its parties is gone.`,
  split_from_template: a =>
    `The template splits ${streamLabel(a.join(':')).toLowerCase()} itself: check it on the board.`,
}

/** A note's words; `null` for a note the dialog says another way (a draft's
 *  missing price is asked for in the draft list). */
export function templateNote(note: string): string | null {
  const [code, ...args] = note.split(':')
  if (code === 'draft_needs') return null
  const words = NOTE_WORDS[code]
  return words ? words(args) : 'The template left a note this view cannot word yet.'
}

/** A draft's type, as 7b's contract list names it (one contract, one name). */
export const draftTypeWords = (type: string) =>
  (TYPE_WORDS as Record<string, string>)[type] ?? UNKNOWN_TYPE

/** A draft's unpriced field, as 7b's editor labels it: its unit in euros, as the
 *  drafts' fields are (`fee_eur_per_year`). */
export function draftFieldWords(type: string, field: string): string {
  const spec = (CONTRACT_FIELDS as Record<string, { key: string, label: string }[]>)[type]
    ?.find(f => f.key === field)
  return spec ? currencyLabel(spec.label, 'EUR') : field.replace(/_/g, ' ')
}
