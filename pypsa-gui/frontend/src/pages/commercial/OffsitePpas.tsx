// The party board's offsite PPA cards (site-commercial-ux 04, K7b; design §7b C9):
// each financial or virtual PPA (a CfD against a reference price, no physical
// flow) and each sleeved PPA, read-only. The contracts' home is 7b: each card
// opens its contract there, and Back returns to the board.
import { useQuery } from '@tanstack/react-query'
import type { ReactNode } from 'react'
import { commercialApi } from '../../api/commercial'
import { librarySeriesLabel } from '../../plainNames'
import { useUIStore } from '../../store/uiStore'
import { money } from '../../utils/money'
import { nk } from '../../utils/queryKeys'
import { withReturnFrom, withReturnFromEconomics } from '../../layout/flowNavigation'
import { useProjectCurrency } from '../results/commercialResults'
import { ACTION } from '../results/investment/actionStyle'
import { NOT_ON_BOARD, OFFSITE_WORDS as W } from '../results/investment/contractWords'
import { requestOpenContract } from '../results/investment/contractModel'
import { cardLabel as L, offsiteCards, type CardParty, type OffsiteCard } from './offsitePpaCards'

const WARN_CHIP = 'border border-warn rounded px-1 text-warn text-[10px] whitespace-nowrap'
const BACK_LABEL = 'Parties'

/** 7b, with contract `id` open when given: the Expert tab, or the Guided block opened and
 *  scrolled to. Back returns to the board (UX 52 condition 1). */
function openContracts(project: string, id: string | null, expert: boolean) {
  const jump = () => {
    if (id) requestOpenContract(project, id)
    if (expert) { useUIStore.getState().requestEconomicsTab('contracts'); return }
    const edit = document.querySelector<HTMLDetailsElement>('[data-testid="commercial-edit-contracts"]')
    if (edit) edit.open = true
    if (!id) document.querySelector<HTMLElement>('[data-testid="commercial-block-contracts"]')
      ?.scrollIntoView?.({ block: 'start' })
  }
  if (expert) withReturnFromEconomics(jump, BACK_LABEL, 'parties')
  else withReturnFrom(jump, BACK_LABEL)
}

function NotSet() {
  return <span className="text-warn" data-testid="offsite-not-set">{W.notSet}</span>
}

function Party({ p }: { p: CardParty | null }) {
  if (!p) return <NotSet />
  return (
    <>{p.name}{!p.onBoard && <> <span className={WARN_CHIP} data-testid="offsite-not-on-board">{NOT_ON_BOARD}</span></>}</>
  )
}

function Row({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="contents">
      <dt className="text-muted">{label}</dt>
      <dd className="text-text">{children}</dd>
    </div>
  )
}

function Card({ card, currency, onEdit, blocked }: {
  card: OffsiteCard; currency: string; onEdit: () => void; blocked?: string
}) {
  const perMwh = (v: number | null) => (v === null ? <NotSet /> : `${money(v, currency)} per MWh`)
  const settles = card.kind === 'sleeved' ? W.settles.sleeved
    : card.baseload ? W.settles.baseload : W.settles.financial
  return (
    <article className="border border-border rounded-card p-2 space-y-1 w-[320px] max-w-full"
             aria-labelledby={`offsite-${card.id}-h`} data-testid={`offsite-card-${card.id}`}>
      <h5 id={`offsite-${card.id}-h`} className="font-semibold">{W.title[card.kind]} · {card.id}</h5>
      <dl className="grid grid-cols-[auto_1fr] gap-x-2 gap-y-0.5">
        <Row label={L('seller')}><Party p={card.seller} /></Row>
        <Row label={L('buyer')}><Party p={card.buyer} /></Row>
        <Row label={L('price')}>{perMwh(card.price)}</Row>
        {card.baseload && (
          <Row label={L('baseload_mw')}>{card.baseloadMw === null ? <NotSet /> : `${card.baseloadMw} MW`}</Row>
        )}
        {card.kind === 'financial' && (
          <Row label={L('reference_price')}>
            {card.reference ? librarySeriesLabel(card.reference.id, card.reference.version) : <NotSet />}
          </Row>
        )}
        {card.kind === 'sleeved' && <>
          <Row label={L('sleeving_party')}><Party p={card.sleevingParty} /></Row>
          <Row label={L('sleeving_fee_eur_per_mwh')}>{perMwh(card.sleevingFee)}</Row>
        </>}
      </dl>
      <p className="text-muted">{settles}</p>
      {card.suspended && <p className="text-muted">{W.suspended}</p>}
      {card.kind === 'financial' && <p className="text-muted" data-testid="offsite-no-flow">{W.noFlow}</p>}
      {blocked
        ? <p className="text-muted">{blocked}</p>
        : <button type="button" className={ACTION} onClick={onEdit}>{W.edit} ›</button>}
    </article>
  )
}

/** The board's offsite PPA block. `participants` and `externals` are the board as edited;
 *  `dirty` blocks the jump out, which would drop the board's unsaved edits. */
export default function OffsitePpas({ participants, externals, dirty }: {
  participants: Array<{ id: string; name?: string }>
  externals: string[]
  dirty: boolean
}) {
  const project = useUIStore(s => s.currentProject)
  const currency = useProjectCurrency()
  // The same query (and key) 7b and section 7's summary read.
  const cfg = useQuery({ queryKey: nk(project, 'commercial', 'config'),
                         queryFn: () => commercialApi.getCommercial() })
  if (cfg.isError) {
    return (
      <p className="text-warn" role="alert" data-testid="offsite-unread">
        {W.unread}{' '}
        <button type="button" className={ACTION} onClick={() => { void cfg.refetch() }}>{W.retry}</button>
      </p>
    )
  }
  if (cfg.isPending) return <p className="text-muted" data-testid="offsite-loading">{W.loading}</p>
  const cards = offsiteCards(cfg.data?.contracts ?? [], participants, externals)
  const blocked = dirty ? W.saveFirst : undefined
  // The mode at the click: the same card serves Guided and Expert.
  const go = (id: string | null) => openContracts(project ?? '', id, useUIStore.getState().uiMode === 'expert')
  if (cards.length === 0) {
    return (
      <p className="text-muted" data-testid="offsite-empty">
        {W.emptyLead}{' '}
        {blocked
          ? <>{W.emptyLink}. {blocked}</>
          : <><button type="button" className={ACTION} onClick={() => go(null)}>{W.emptyLink} ›</button>.</>}
      </p>
    )
  }
  return (
    <div className="flex flex-wrap gap-2" data-testid="offsite-cards">
      {cards.map(c => <Card key={c.id} card={c} currency={currency} blocked={blocked}
                            onEdit={() => go(c.id)} />)}
    </div>
  )
}
