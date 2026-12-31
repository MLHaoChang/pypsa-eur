// The Guided Results headline (guided-results 01; owner decisions UX-NEXT-1,
// VISUALS-1, EXPERT-GUIDED-1): the figures that answer "did it pass, and what is
// it worth", then one chart, reliability against the goal.
//
// Nothing is computed here. Reliability and the NPV are the chapter tiles' own
// reads (`useChapterTiles`), LCOE is the Expert headline strip's card
// (`/results/headline_kpis`), so a figure reads the same in Guided and Expert.
// Each figure keeps its own source and state; when some are current and others
// out of date, one line says which (GK B G1).
import { StageGoalList } from '../../../components/StageGoalList'
import { decidingCase, type AssumedCases } from '../../results/assumedData'
import Kpi from '../../../components/Kpi'
import { useUIStore } from '../../../store/uiStore'
import { WhyThisNumber } from './WhyThisNumber'
import { Skeleton } from '../../../components/Skeleton'
import type { ResultStateKind } from '../../../components/ResultState'
import { ChartFrame, chartFigure, ChartSourceProvider, CHART_TICK } from '../../../components/charts/chartTheme'
import { showResultsTab } from '../../../layout/flowNavigation'
import { SECTION_META } from '../../../layout/flowSections'
import type { HeadlineCard } from '../../../api/simulation'
import { HEADLINE_WORDS, headlineFigure } from '../../results/headlineWords'
import { useHeadlineKpis } from '../../results/HeadlineStrip'
import { tileHint, type ChapterInputs, type ChapterOpen, type ChapterTile } from '../chapters'
import { useChapterTiles } from '../ChaptersSection'
import { TABS } from '../../Results'
import { useHubDesignStore } from '../hubDesignStore'
import { useResultsOutOfDate } from '../../../hooks/useResultsOutOfDate'
import { useOutOfDateReasons } from '../../../components/ResultsOutOfDate'
import InvestmentCaseRunPanel from '../../results/investment/InvestmentCaseRunPanel'
import { useInvestmentCaseRun } from '../../results/investment/useInvestmentCaseRun'
import { failedReadState } from '../../../components/ResultState'

/** The chapter tiles whose figure the headline shows; the tiles below then leave the number out. */
export const HEADLINED = ['reliability', 'investment'] as const

/** One figure of the headline, as the mixed-source line needs it. */
export interface HeadlineFigureState {
  label: string; state: ResultStateKind
  /** The server could not tell whether the figure is current (GK B F1): it is never "ready". */
  freshnessUnknown?: boolean
}

const listed = (labels: string[]) =>
  labels.length === 1 ? labels[0] : `${labels.slice(0, -1).join(', ')} and ${labels[labels.length - 1]}`

/** "Not all figures describe the current design: …" when some are current and some are not, or may not be.
 *
 *  The rule (GK B G1, F2): each figure's "ready" is its own exact check against the current network —
 *  the study by `network_revision`, LCOE by its stale flag or assumptions hash, the IC by its own
 *  verdict check. So when every figure is ready, all describe the same revision and no line is needed;
 *  out-of-date (or unknown) beside ready is the case this line names. */
export function mixedSourceNote(figures: HeadlineFigureState[]): string | null {
  const unknown = figures.filter(f => f.freshnessUnknown).map(f => f.label)
  const stale = figures.filter(f => !f.freshnessUnknown && f.state === 'stale').map(f => f.label)
  const ready = figures.some(f => !f.freshnessUnknown && f.state === 'ready')
  if ((!stale.length && !unknown.length) || !ready) return null
  const parts = [
    ...(stale.length ? [`${listed(stale)} ${stale.length === 1 ? 'is' : 'are'} out of date`] : []),
    ...(unknown.length ? [`${listed(unknown)} may not be current`] : []),
  ]
  return `Not all figures describe the current design: ${parts.join('; ')}.`
}

/** The LCOE card's state as a tile shows it; "zero" is a figure. */
function cardState(card: HeadlineCard): ResultStateKind {
  return card.state === 'zero' ? 'ready' : card.state
}

/** The Expert Results tab's own name, so the link says where it goes in Expert's words. */
const tabLabel = (tab: string): string | null => TABS.find(t => t.id === tab)?.label ?? null

function openTile(open: ChapterOpen, setStep: ReturnType<typeof useHubDesignStore.getState>['setStep']) {
  if ('step' in open) { setStep(open.step, { user: true }); return }
  if (open.panel === 'results') {
    showResultsTab(open.tab, { section: open.section, from: 'Results' })
    if (open.report) useUIStore.getState().requestEhReport()
  }
}

/** The way into the Expert tab that holds the same figure; Back returns here (withReturn). */
function OpenLink({ label, onClick, testId }: { label: string; onClick: () => void; testId: string }) {
  return (
    <button type="button" data-testid={testId} onClick={onClick}
      className="self-start text-[11.5px] text-accent hover:underline">{label} ›</button>
  )
}

/** Each figure carries its own state (UX 23, 1). The study's figure is the one exception: the card's
 *  banner ("These results are from an earlier study") is its mark, so it only dims under it. */
function shown(state: ResultStateKind, studyBanner: boolean): { state: ResultStateKind; dimmed: boolean } {
  return state === 'stale' && studyBanner ? { state: 'ready', dimmed: true } : { state, dimmed: false }
}

function TileFigure({ tile, testId, studyBanner = false, dimmed = false }: {
  tile: ChapterTile; testId: string; studyBanner?: boolean
  /** Freshness unknown (GK B F1): the figure stays, dimmed under the card's line, never plain ready. */
  dimmed?: boolean
}) {
  const view = shown(tile.state, studyBanner)
  const setStep = useHubDesignStore(s => s.setStep)
  const o = tile.open
  const tab = 'step' in o ? null : o.panel === 'results' ? tabLabel(o.tab) : null
  return (
    <div className="flex flex-col gap-1">
      <Kpi headline testId={testId} lead={tile.lead} label={tile.label} value={tile.value} unit={tile.unit} basis={tile.basis}
        state={view.state} dimmed={view.dimmed || dimmed}
        reason={tile.reason} fromStudy={tile.fromStudy} hint={tileHint(tile)}
        action={'step' in o ? { label: 'Go to Goal', onClick: () => openTile(o, setStep) } : undefined} />
      {tile.warning && <p className="text-[11.5px] text-warn" data-testid={`${testId}-warning`}>{tile.warning}</p>}
      {tab && <OpenLink label={tab} testId={`${testId}-open`} onClick={() => openTile(o, setStep)} />}
    </div>
  )
}

/** A project type whose Expert strip has no LCOE card: said in words, never a blank tile (UX 23, 2). */
export const LCOE_NOT_APPLICABLE = 'Not applicable for this project type.'

/** No figures from `/results/headline_kpis` yet: it answers 204 until the project itself is solved. */
const READINESS = SECTION_META.find(m => m.id === 'readiness')?.label ?? 'Readiness and run'
/** The step in plain words, no second link (the NPV figure already opens the Investment case; UX 23, 3). */
export const LCOE_NO_SOLVE = `To get it, solve the project in ${READINESS}, then run its investment case.`
/** The strip's own words when the read fails. */
export const LCOE_UNREAD = 'The headline figures could not be read.'

/** `read`: what the headline read gave: a response (with or without an LCOE card), none yet (204), or a failure. */
function LcoeFigure({ read }: { read: { kind: 'card'; card: HeadlineCard | null } | { kind: 'none' } | { kind: 'failed'; error: unknown } }) {
  const words = HEADLINE_WORDS.lcoe
  // A 204 after an edit that follows a run is "out of date", not "never solved" (UX ruling (ag)).
  const outOfDate = useResultsOutOfDate()
  const why = useOutOfDateReasons()
  if (read.kind !== 'card' || !read.card) {
    const [state, reason]: [ResultStateKind, string] = read.kind === 'failed' ? [failedReadState(read.error), LCOE_UNREAD]
      : read.kind === 'none' ? (outOfDate ? ['stale', why.reason] : ['not_run', LCOE_NO_SOLVE]) : ['not_applicable', LCOE_NOT_APPLICABLE]
    return <Kpi headline testId="hub-results-lcoe" label={words.label} value="" state={state} reason={reason} />
  }
  const card = read.card
  const { value, basis } = headlineFigure(card)
  // No link of its own: LCOE lives on the Investment case tab, which the NPV figure already opens
  // (one entry point per destination, UX 23, 5).
  // After an input edit the card is the last run's (provenance-graph 14): shown, marked stale.
  const shownStale = outOfDate && cardState(card) === 'ready'
  return (
    <Kpi headline testId="hub-results-lcoe" label={words.label} value={value} basis={basis}
      caveat={card.caveat} state={shownStale ? 'stale' : cardState(card)}
      reason={shownStale ? why.figures : card.reason ?? undefined} />
  )
}

/** The CO₂ limit goal's figure (DC review 02): the Expert strip's card, with
 *  its limit line; Emissions holds the limit's rows, opened in the Results
 *  panel with "Back to Results" (UX GO on DC 02 (4)). */
export function Co2Figure({ card }: { card: HeadlineCard }) {
  const words = HEADLINE_WORDS.co2_annual
  const { value, basis } = headlineFigure(card)
  return (
    <Kpi headline testId="hub-results-co2" label={words.label} value={value} basis={basis}
      state={cardState(card)} reason={card.reason ?? undefined}
      link={{ label: `${words.tabLabel} ›`, onClick: () => showResultsTab(words.tab, { from: 'Results' }) }} />
  )
}

/** A hydrogen card (guided-results 11): the Expert strip's figure, read from the lcoh result; no link,
 *  since the tab that holds it is Expert-only. */
export function HydrogenFigure({ card }: { card: HeadlineCard }) {
  const words = HEADLINE_WORDS[card.id]
  const { value, basis } = headlineFigure(card)
  return (
    <Kpi headline testId={`hub-results-${card.id.replace('_', '-')}`} label={words.label} value={value} basis={basis}
      state={cardState(card)} reason={card.reason ?? undefined} />
  )
}

/** The pill when the shortfall is under the goal but a feeder bound holds the verdict back. */
export const FEEDER_HELD_PILL = 'Under goal · verdict not decided'
/** template-e2e 21: the goal is under the smallest shortfall the run can show,
 *  so a 0 h/yr bar says nothing about it: neutral, never the pass green. */
export const BELOW_FLOOR_PILL = 'Too few runs to tell'
/** The good and the bad case of assumed failure data disagree, or one of them is not decided. */
export const ASSUMED_HELD_PILL = 'Verdict not decided'

/** Shortfall against the goal: one bar, the goal as a marker, the study's interval when it gave one. */
export function ReliabilityBullet({ lole: figure, target, ci: runs, stale, freshnessUnknown = false, feederBound = false, belowFloor = false, criticalLoadShort = false, noFailureData = false, assumed = null, period = null }: {
  /** The period of a staged plan the hours are for (E4-11). */
  period?: string | null
  lole: number; target: number | null; ci: [number, number | null] | null; stale: boolean; freshnessUnknown?: boolean
  /** The verdict is not decided, by a feeder bound (GK A F6') or by the draws (E4-32): under the goal is not a pass. */
  feederBound?: boolean
  belowFloor?: boolean
  /** The critical load studied is below the IT load (E6-04): under the goal is not a pass. */
  criticalLoadShort?: boolean
  /** The figure counts supply without failure data as never failing, so under the goal is not a pass. */
  noFailureData?: boolean
  /** Both cases of assumed failure data: the bar is the average where there is one, else the case that decides, or the
   *  good one when none does; the line runs from the good to the bad one. */
  assumed?: AssumedCases | null
}) {
  const lole = assumed ? assumed.average ?? decidingCase(assumed) ?? assumed.good : figure
  const range: [number, number | null] | null = !assumed ? runs : assumed.bad == null || assumed.missedIn ? null : [assumed.good, assumed.bad]
  const undecided = noFailureData || (assumed != null && decidingCase(assumed) == null)
  const top = Math.max(lole, target ?? 0, range?.[1] ?? 0) * 1.2 || 1
  const x = (v: number) => `${Math.min(100, (v / top) * 100)}%`
  // Rounded as the KPI tile rounds it, so the chart's title and the tile never disagree.
  const words = (v: number) => chartFigure(`${v} h/yr`)
  // The goal is the user's own number: written as the tile's basis writes it ("the goal is 3 h/yr").
  const goalWords = (v: number) => `${Number(v.toPrecision(6))} h/yr`
  const pass = target != null && lole <= target
  // A goal near the axis start: its tick takes the unit, the 0 tick steps aside.
  const goalNearZero = target != null && target / top < 0.2
  // A range that rounds to one value says nothing: it is left out, line and words.
  const ci = range && (range[1] === null || words(range[0]) !== words(range[1])) ? range : null
  // A missed goal's range has no upper end (E4-32): the line runs to the edge of the chart.
  const ciEnd = ci ? ci[1] ?? top : 0
  const ciWords = ci && (ci[1] === null ? `above ${words(ci[0])}` : `${words(ci[0])} to ${words(ci[1])}`)
  const shown = undecided && ciWords && assumed?.average == null ? ciWords : words(lole)
  const title = assumed?.missedIn && assumed.bad != null
    ? `Reliability goal not reached in either case, in different periods: ${words(assumed.good)} in ${assumed.missedIn[0]} in the good case, ${words(assumed.bad)} in ${assumed.missedIn[1]} in the bad case`
    : target != null
    ? `Expected shortfall ${shown}${period ? ` in the ${period} period` : ''}, goal ${goalWords(target)}`
    : `Expected shortfall ${shown}${period ? ` in the ${period} period` : ''}, no reliability goal set`
  // The band is not the only cue: the result is also said in words (UX 23, 7).
  // Under the goal but held back by a feeder bound: neutral, never the pass green (UX 2, #1729).
  const held = undecided || (pass && (feederBound || belowFloor || criticalLoadShort))
  const against = target == null ? null : undecided ? ASSUMED_HELD_PILL : held ? (belowFloor ? BELOW_FLOOR_PILL : FEEDER_HELD_PILL)
    : pass ? 'Within goal' : 'Above goal'
  return (
    <ChartSourceProvider value={{ line: `Reliability study · Monte Carlo${freshnessUnknown ? " · can't tell if current" : ''}`, stale }}>
      <ChartFrame testId="hub-results-reliability-chart" title={title} bodyClassName="px-4 py-3"
        right={against && (
          <span data-testid="hub-results-reliability-against"
            className={`text-[11.5px] font-semibold ${held ? 'text-muted' : pass ? 'text-success' : 'text-danger'}`}>{against}</span>
        )}>
        <div role="img"
          aria-label={[title, against, ci && (ci[1] === null ? `likely above ${words(ci[0])}`
            : assumed ? `from ${words(ci[0])} in the good case to ${words(ci[1])} in the bad case` : `likely between ${words(ci[0])} and ${words(ci[1])}`), 'lower is better']
            .filter(Boolean).join(', ')}
          className="relative h-7">
          <div className="absolute inset-y-2 left-0 right-0 rounded-sm bg-bg-2" />
          {target != null && (
            // The allowed band: up to the goal passes.
            <div className="absolute inset-y-2 left-0 rounded-sm bg-success/15" style={{ width: x(target) }} />
          )}
          <div data-testid="hub-results-reliability-bar"
            className={`absolute inset-y-2 left-0 rounded-sm ${target == null ? 'bg-accent' : undecided || (pass && (belowFloor || criticalLoadShort)) ? 'bg-muted' : pass ? 'bg-success' : 'bg-danger'}`}
            // A zero still shows a mark at the axis.
            style={{ width: x(lole), minWidth: 3 }} />
          {ci && (
            // The likely range: a line with end caps over the bar, named under the axis.
            <div data-testid="hub-results-reliability-ci"
              className={`absolute top-1/2 h-2.5 -translate-y-1/2 border-text ${ci[1] === null ? 'border-l' : 'border-x'}`}
              style={{ left: x(ci[0]), width: `calc(${x(ciEnd)} - ${x(ci[0])})` }}>
              <div className="absolute top-1/2 h-px w-full bg-text" />
            </div>
          )}
          {target != null && (
            <div data-testid="hub-results-reliability-goal" className="absolute inset-y-0 w-0.5 bg-text"
              style={{ left: x(target) }} />
          )}
        </div>
        {/* DC COH 03: the goal tick carries the goal as the title writes it; the
            axis end (a margin past the largest figure) is not labelled, so no
            second figure reads as the goal. The 0 tick carries the axis unit (UX #1342);
            a goal near zero drops it, and the goal tick carries the unit instead. */}
        <div data-testid="hub-results-reliability-ticks" className="relative mt-1 h-3" aria-hidden="true" style={CHART_TICK}>
          {!goalNearZero && <span className="absolute left-0">0 h/yr</span>}
          {target != null && (
            <span data-testid="hub-results-reliability-goal-tick"
              className={`absolute whitespace-nowrap ${goalNearZero ? '' : '-translate-x-1/2'}`}
              style={{ left: x(target) }}>Goal {goalWords(target)}</span>
          )}
        </div>
        {ci && (
          <p data-testid="hub-results-reliability-ci-words" className="mt-1 text-[10.5px] text-muted">
            {assumed && ci[1] !== null ? `${assumed.average == null ? '' : 'The bar is the average. '}The line runs from the good case (${words(ci[0])}) to the bad case (${words(ci[1])}) of ${
              [(assumed.average == null || assumed.failureData) && 'the assumed failure data',
                assumed.average != null && 'how often several units fail at the same time'].filter(Boolean).join(' and of ')}.`
              : `The line marks the likely range: ${ciWords}.`}
          </p>
        )}
        {noFailureData && (
          <p data-testid="hub-results-reliability-no-data" className="mt-1 text-[10.5px] text-muted">
            Supply without failure data is counted as never failing, so the real shortfall can be higher.
          </p>
        )}
        {undecided && assumed != null && assumed.bad == null && (
          <p data-testid="hub-results-reliability-good-only" className="mt-1 text-[10.5px] text-muted">
            {assumed.average == null ? 'This is the good case. There is no bad case.' : 'There is no bad case.'}
          </p>
        )}
        <p className="mt-1 text-[10.5px] text-muted" aria-hidden="true">Expected shortfall (h/yr) · lower is better</p>
      </ChartFrame>
    </ChartSourceProvider>
  )
}

export function ResultsHeadline({ reliability, cost, costEur = null, ci, freshnessUnknown = false }: {
  reliability: ChapterInputs['reliability']
  /** The study ran, but the server could not tell whether the network changed since (GK B F1). */
  freshnessUnknown?: boolean
  /** The study's cost tile, unchanged (P24-FE gate B1), placed with the figures. */
  cost: React.ReactNode
  /** The study's design cost, for its "Why this number". */
  costEur?: number | null
  ci: [number, number | null] | null
}) {
  const { tiles, icReport } = useChapterTiles(reliability)
  // Guided runs the investment case from its figure (issue 22, S2b), with the
  // same panel and words as Expert's Investment case.
  const icRun = useInvestmentCaseRun()
  const headline = useHeadlineKpis()
  const lcoe = headline.data?.cards.find(c => c.id === 'lcoe') ?? null
  // Only while a CO₂ limit is set: the backend sends the card then (DC review 02).
  const co2 = headline.data?.cards.find(c => c.id === 'co2_annual') ?? null
  // Only where the network has an electrolyser: the backend sends the cards then (guided-results 11).
  const h2Cards = (headline.data?.cards ?? []).filter(c => c.id === 'hydrogen_cost' || c.id === 'hydrogen_output')
  const rel = tiles.find(t => t.id === 'reliability')
  const npv = tiles.find(t => t.id === 'investment')
  const figures: HeadlineFigureState[] = [
    ...[rel, npv].filter((t): t is ChapterTile => !!t).map(t => ({
      // The lead ("What the design is worth") reads as a list item; the ruled name holds a comma.
      label: t.lead ?? t.label, state: t.state, freshnessUnknown: freshnessUnknown && t.id === 'reliability',
    })),
    ...(lcoe ? [{ label: HEADLINE_WORDS.lcoe.label, state: cardState(lcoe) }] : []),
    ...(co2 ? [{ label: HEADLINE_WORDS.co2_annual.label, state: cardState(co2) }] : []),
    ...h2Cards.map(c => ({ label: HEADLINE_WORDS[c.id].label, state: cardState(c) })),
  ]
  const note = mixedSourceNote(figures)
  return (
    <section aria-label="Headline figures" data-testid="hub-results-headline" className="flex flex-col gap-2">
      <div className="grid grid-cols-2 gap-2">
        {rel && <div className="flex flex-col gap-1 self-start"><TileFigure tile={rel} testId="hub-results-reliability" studyBanner={reliability.stale === true}
          dimmed={freshnessUnknown} />{!reliability.noVerdict && <WhyThisNumber figure="expected_shortfall" />}</div>}
        {cost && <div className="flex flex-col gap-1 self-start">{cost}{costEur != null && <WhyThisNumber figure="design_cost" value={costEur} />}</div>}
        {npv && (
          <div className="flex flex-col gap-1 self-start">
            {/* The panel states "not run yet" and a refusal's needs itself: the figure's reason steps aside. */}
            <TileFigure testId="hub-results-npv" tile={npv.state === 'not_run' || icRun.blocker
              ? { ...npv, reason: undefined } : npv} />
            <InvestmentCaseRunPanel run={icRun} mode="guided" report={icReport} stateShown />
          </div>
        )}
        {/* The tile's place is kept while the figures load, so the grid does not move (as Expert's strip). */}
        {headline.isLoading ? (
          <div role="status" aria-busy="true" data-testid="hub-results-headline-loading">
            <span className="sr-only">Loading the headline figures…</span>
            <Skeleton className="min-h-[96px]" />
          </div>
        ) : (
          <LcoeFigure read={headline.isError ? { kind: 'failed', error: headline.error } : headline.data ? { kind: 'card', card: lcoe } : { kind: 'none' }} />
        )}
        {co2 && <Co2Figure card={co2} />}
        {h2Cards.map(c => <HydrogenFigure key={c.id} card={c} />)}
      </div>
      {note && <p role="note" data-testid="hub-results-mixed" className="text-[11.5px] text-muted">{note}</p>}
      {reliability.lole != null && (
        <ReliabilityBullet lole={reliability.lole} target={reliability.target} ci={ci}
          stale={reliability.stale === true} freshnessUnknown={freshnessUnknown}
          feederBound={reliability.feederBound === true} belowFloor={reliability.belowFloor === true} criticalLoadShort={reliability.criticalLoadShort === true} noFailureData={reliability.noFailureData === true} assumed={reliability.assumed} period={reliability.period} />
      )}
      <StageGoalList stages={reliability.stages} worst={reliability.worstStage} goal={reliability.target != null} note={reliability.stagesNote} />
    </section>
  )
}
