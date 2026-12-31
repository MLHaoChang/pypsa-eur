// The party board's offsite PPA cards (site-commercial-ux 04, K7b; design §7b C9):
// which stored contracts get a card, and what each card says. One rule with the
// backend (`contracts.offsite_ppa_kind`), pinned by `offsitePpaCases.json`.
import type { CommercialContract, LibraryRef, PpaContract } from '../../api/types'
import { sameParty } from '../results/investment/ppaDispatch'
import { CONTRACT_FIELDS } from '../results/investment/contractModel'

/** The PPA fields a card shows, in its row order. */
export const CARD_FIELDS = ['seller', 'buyer', 'price', 'baseload_mw', 'reference_price',
                            'sleeving_party', 'sleeving_fee_eur_per_mwh'] as const
export type CardField = typeof CARD_FIELDS[number]

/** A card row's label: 7b's own word for the field (`CONTRACT_FIELDS`, UX rule: one word map),
 *  without its unit, which the value carries ("price (per MWh)" → "Price"). */
export function cardLabel(key: CardField): string {
  const spec = CONTRACT_FIELDS.ppa.find(f => f.key === key)
  if (!spec) throw new Error(`7b has no PPA field ${key}`)
  const word = spec.label.replace(/\s*\([^)]*\)\s*$/, '')
  return word.charAt(0).toUpperCase() + word.slice(1)
}

export type OffsiteKind = 'financial' | 'sleeved'

/** The card a contract gets: a financial or virtual PPA (settled "financial", or a
 *  baseload PPA, financial on its fixed shape), a sleeved PPA, or none. A CfD stays in 7b. */
export function offsiteKind(c: Pick<CommercialContract, 'type'> & Record<string, unknown>): OffsiteKind | null {
  if (c.type !== 'ppa') return null
  if (c.kind === 'sleeved') return 'sleeved'
  if (c.settlement === 'financial' || c.kind === 'baseload') return 'financial'
  return null
}

const num = (v: unknown): number | null => (typeof v === 'number' && Number.isFinite(v) ? v : null)
const text = (v: unknown): string | null => (typeof v === 'string' && v.trim() ? v : null)

/** A party as the card shows it: its board name, or the stored name flagged as not on the board. */
export interface CardParty { name: string; onBoard: boolean }
export interface OffsiteCard {
  id: string
  kind: OffsiteKind
  baseload: boolean
  seller: CardParty | null
  buyer: CardParty | null
  price: number | null
  baseloadMw: number | null
  reference: LibraryRef | null
  suspended: boolean
  sleevingParty: CardParty | null
  sleevingFee: number | null
}

/** The board's parties: participants by name (their id where unnamed), externals by themselves. */
export function boardParty(stored: unknown, participants: Array<{ id: string; name?: string }>,
                           externals: string[]): CardParty | null {
  const v = text(stored)
  if (v === null) return null
  const p = participants.find(x => sameParty(x.id, v))
  if (p) return { name: p.name?.trim() || p.id, onBoard: true }
  const e = externals.find(x => sameParty(x, v))
  return e ? { name: e, onBoard: true } : { name: v, onBoard: false }
}

/** One card per offsite PPA, in the stored list's order. */
export function offsiteCards(contracts: CommercialContract[],
                             participants: Array<{ id: string; name?: string }>,
                             externals: string[]): OffsiteCard[] {
  const party = (v: unknown) => boardParty(v, participants, externals)
  return contracts.flatMap(raw => {
    const r = raw as unknown as Record<string, unknown> & Pick<CommercialContract, 'type'>
    const kind = offsiteKind(r)
    if (!kind) return []
    const c = raw as PpaContract
    const baseload = c.kind === 'baseload'
    return [{
      id: String(c.id ?? ''), kind, baseload,
      seller: party(c.seller), buyer: party(c.buyer),
      price: num(c.price),
      baseloadMw: baseload ? num(c.baseload_mw) : null,
      reference: kind === 'financial' ? (c.reference_price ?? null) : null,
      // The financial form's clause: null or absent is the model's default (true); baseload has none.
      suspended: kind === 'financial' && !baseload && c.suspend_on_negative_price !== false,
      sleevingParty: kind === 'sleeved' ? party(c.sleeving_party) : null,
      sleevingFee: kind === 'sleeved' ? num(c.sleeving_fee_eur_per_mwh) : null,
    }]
  })
}
