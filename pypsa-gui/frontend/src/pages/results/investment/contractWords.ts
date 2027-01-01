// The words of section 7b, Contracts & PPAs (SCU04 K7a). One map per idea, so
// the list, the editors and anything that later says the same thing (the chat,
// the workbook) read one place (UX rule ah). No ids or enums reach the page.
import type { ContractType } from './contractModel'
import { SYMBOL } from '../../../utils/money'
import type { DispatchRefusal } from './ppaDispatch'

/** "price (per MWh)" in the project's currency: "price (€ per MWh)". */
export const currencyLabel = (label: string, currency: string): string =>
  label.replace(/\((per [^)]+)\)/, `(${SYMBOL[currency] ?? currency} $1)`)

/** Each contract type, as the list, the "Add a contract" select and section 7's summary name it. */
export const TYPE_WORDS: Record<ContractType, string> = {
  ppa: 'PPA', cfd: 'CfD', dr: 'Demand response', lease: 'Lease', eaas: 'Energy as a service',
  retail: 'Retail',
}

/** The stored choices of the selects, in words (by field key, then value). */
export const OPTION_WORDS: Record<string, Record<string, string>> = {
  kind: { pay_as_produced: 'pay as produced', baseload: 'baseload',
          as_consumed_btm: 'as consumed, behind the meter', sleeved: 'sleeved' },
  pricing: { fixed: 'fixed price', market_plus_premium: 'market price plus a premium' },
  reference: { interval: 'each interval', monthly_capture: 'monthly capture price' },
  settlement: { physical: 'physical (energy delivered)',
                financial: 'financial (settled against the reference price)' },
}

export const optionWord = (key: string, value: string): string =>
  OPTION_WORDS[key]?.[value] ?? value.replace(/_/g, ' ')

/** One phrase for the dispatch idea: the chip, the checkbox and the line (UX condition 1). */
export const DISPATCH_WORDS = {
  changes: 'Changes the dispatch',
  settles: 'Settles after the solve',
  /** The row's flag for a stored tick the rule refuses. */
  refusedChip: 'Changes the dispatch: refused',
  checking: 'Checking whether this PPA can change the dispatch…',
  unread: 'Whether this PPA can change the dispatch is not known: the assets could not be read.',
  key: 'Changes the dispatch: the solve prices this PPA into the plan. Settles after the solve: '
    + 'the bill and the ledger settle it on the solved dispatch.',
  /** Under an eligible PPA's checkbox: the two refusals the form cannot judge (GK B condition 2). */
  eligible: 'This PPA can change the dispatch. The solve still checks that the snapshots are dates '
    + 'and, for an indexed price, that the investment periods are years.',
  /** The ineligible line, cause first; the reason follows as its own sentence. */
  ineligible: (reason: string) => `Settles after the solve: it does not change the dispatch. ${reason}`,
  /** A stored "changes the dispatch" the rule refuses: kept, flagged (GK B condition 3). */
  storedButRefused: 'Saved as changing the dispatch, which the solve will refuse. Untick it to settle after the solve.',
}

/** Why a PPA cannot change the dispatch, one sentence each (ppaDispatch.ts). */
export const DISPATCH_REASON_WORDS: Record<DispatchRefusal, string> = {
  financial_settlement: 'A financial PPA settles against the reference price.',
  site_not_buyer: 'Only a PPA the site buys from can change it.',
  not_pay_as_produced: 'Only a pay-as-produced PPA can change it.',
  not_fixed_price: 'Only a fixed price can change it.',
  volume_cap: 'A volume cap is a yearly limit, not a price per MWh.',
  asset_twice: 'An asset is picked twice.',
  not_generator: 'Every asset must be a generator in the network.',
  not_on_site: 'Every asset must be an on-site generator, behind the site meter.',
  asset_in_two: 'An asset is already in another PPA that changes the dispatch.',
}

export const tenorWords = (years: unknown): string | null =>
  typeof years === 'number' && Number.isFinite(years) ? `${years} ${years === 1 ? 'year' : 'years'}` : null

export const NOT_IN_NETWORK = 'not in the network'
/** A stored asset the network has, of a class this contract type cannot take. */
export const NOT_FOR_TYPE = 'not a kind this contract takes'
export const UNKNOWN_TYPE = 'Contract of an unknown type'
export const TARIFF_GONE = 'A tariff no longer in this project'
export const NOT_ON_BOARD = 'not on the party board'

/** The party board's offsite PPA cards (SCU04 K7b, design §7b C9). A card's facts are
 *  label rows, so a missing value reads "not set" on its own row, never inside a sentence.
 *  The row labels are 7b's own field words (`offsitePpaCards.cardLabel`). */
export const OFFSITE_WORDS = {
  heading: 'Offsite PPAs',
  title: { financial: 'Financial PPA', sleeved: 'Sleeved PPA' },
  notSet: 'not set',
  /** How the money runs, one sentence per settlement the 7b form offers (UX condition 4). */
  settles: {
    financial: 'Settles the difference each interval on the covered output. When the reference price is below the PPA price, '
      + 'the buyer pays the seller the difference. When it is above, the seller pays the buyer.',
    baseload: 'Settles the difference each interval on the fixed baseload, not on the output. When the reference price is below the PPA price, '
      + 'the buyer pays the seller the difference. When it is above, the seller pays the buyer.',
    sleeved: 'The buyer pays the seller the price on the delivered output, and pays the sleeving party '
      + 'its fee on all the output.',
  },
  suspended: 'Not paid in intervals with a negative reference price.',
  noFlow: 'No energy flows under it: it is not in the Energy flow chart.',
  edit: 'Edit in Contracts & PPAs',
  emptyLead: 'No offsite PPA. Add a financial or sleeved PPA in',
  emptyLink: 'Contracts & PPAs',
  loading: 'Loading the offsite PPAs…',
  unread: 'The offsite PPAs could not be read.',
  retry: 'Try again',
  saveFirst: 'Save or discard the party changes first, then open it.',
} as const
