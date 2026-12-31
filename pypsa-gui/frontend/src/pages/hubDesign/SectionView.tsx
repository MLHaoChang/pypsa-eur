import TimeBaseFidelity from '../../components/timeBase/TimeBaseFidelity'
import type { ReactNode } from 'react'
import { AlertTriangle, Info, XCircle } from 'lucide-react'
import { FlowStateDot } from '../../components/FlowStateDot'
import { FLOW_STATE_WORDS, type FlowItem, type FlowSectionId } from '../../api/flow'
import { countOpen, countWords, fieldWords, isOpenItem } from '../../utils/flowItems'
import { useProjectFlow } from '../../hooks/useProjectFlow'
import { SectionNotInScope } from '../../components/flowScope/NotInScopeGroup'
import { useFieldWord } from '../../hooks/useFieldWord'
import { useRunGate } from '../../hooks/useRunGate'
import { useUIStore } from '../../store/uiStore'
import { AssumptionsCard, isAssumedItem } from './AssumptionsCard'
import { CommercialCard } from './cards/CommercialCard'
import { SectionHoldings } from './SectionHoldings'
import { BackupAndPowerCard } from './cards/BackupAndPowerCard'
import { DcLoadCard } from './cards/DcLoadCard'
import { DcLayoutSummary } from './cards/DcLayoutFields'
import { LoadSmoothingBlock } from './cards/LoadSmoothingCard'
import { PowerQualityBlock } from './cards/PowerQualityCard'
import { DcCoolingPlantBlock } from './cards/DcCoolingPlant'
import { useSizedAssets } from './useHubData'
import { ExpertOnlyLines } from './ExpertOnlyLines'
import { GridCodeSelect } from '../../components/GridCodeSelect'
import { GoalStudyRun } from './shared/GoalStudyRun'
import { NextSectionButton } from '../../components/NextSectionButton'
import { sectionMeta } from '../../layout/flowSections'
import { SITE_LOCATION_CODE } from '../../hooks/useSiteLocationGate'
import { openFlowTarget, openFlowTargetInPlace, openSiteAnchor, openSectionInExpert, withReturnFrom } from '../../layout/flowNavigation'
import { PROCESS_UNIT_ITEM } from '../../layout/paletteData'
import { SectionTitle } from '../../components/PageKit'

// One flow section in Guided: its name and state, the items that are still to
// do or to check (a Guided user never has a blocker hidden: the field is named
// and one button shows it in Expert, design §3.5), then the section's card.

/** One open item. `expert`: Expert's study-chain card, where "here" is already Expert, so only its one opener shows. */
export function ItemRow({ item, expert = false }: { item: FlowItem, expert?: boolean }) {
  const Icon = item.severity === 'error' ? XCircle : item.severity === 'warning' ? AlertTriangle : Info
  const tone = item.severity === 'error' ? 'text-danger' : item.severity === 'warning' ? 'text-warn' : 'text-muted'
  const words = useFieldWord()
  // The site-location blocker names its input, "Site location", as the card does.
  const field = item.code === SITE_LOCATION_CODE ? `${sectionMeta(item.target.section).label} › Site location`
    : fieldWords(item.target, words, item.message)
  return (
    <li data-testid="section-item" data-severity={item.severity}
      className="flex items-start gap-2 text-[12px] text-text">
      <Icon size={13} className={`mt-0.5 shrink-0 ${tone}`} />
      <span className="flex-1">
        {item.message}
        {field && <span className="text-muted"> ({field})</span>}
      </span>
      {/* A study-chain row has no field to open and no Expert place that lists it. */}
      {item.source !== 'study_chain' && (<>
      {!expert && <button type="button" data-testid="section-item-open"
        onClick={() => item.code === SITE_LOCATION_CODE ? openSiteAnchor() : openFlowTargetInPlace(item.target)}
        title={`Open ${field ?? 'this field'} here`}
        className="shrink-0 inline-flex items-center gap-1 text-[11px] text-link underline underline-offset-2">
        Open here ›
      </button>}
      <button type="button" data-testid="section-item-expert"
        onClick={() => item.code === SITE_LOCATION_CODE && expert ? openSiteAnchor() : openFlowTarget(item.target)}
        title={expert ? `Open ${field ?? 'this field'}` : 'Open this section in Expert'}
        className="shrink-0 text-[11px] text-link underline underline-offset-2">
        {expert ? 'Open ›' : 'Open in Expert ›'}
      </button>
      </>)}
    </li>
  )
}

export function SectionView({ id, onNext, children }: {
  id: FlowSectionId
  /** Moves the rail to another section: the "Next" step under the card. */
  onNext?: (to: FlowSectionId) => void
  children?: ReactNode
}) {
  const meta = sectionMeta(id)
  const { section, isError } = useProjectFlow()
  const s = section(id)
  const guidedProject = useUIStore(st => st.uiMode === 'guided' ? st.currentProject : null)
  const stateless = id === 'readiness' || id === 'results'
  const open = (s?.items ?? []).filter(isOpenItem)
  const assumed = open.filter(isAssumedItem)
  const items = open.filter(i => !isAssumedItem(i))
  const infos = (s?.items ?? []).filter(i => !i.acknowledged && i.severity === 'info')
  // The step rail's rule: the open-item count where there is one, else the state word.
  const stateWord = countWords(countOpen(s?.items ?? [])) || FLOW_STATE_WORDS[s?.state ?? 'unknown']
  return (
    <div data-testid={`section-view-${id}`} className="flex flex-col gap-4">
      <div className="flex items-center gap-2">
        <span className="font-mono text-body text-muted">{meta.number}</span>
        <SectionTitle>{meta.label}</SectionTitle>
        {!stateless && <FlowStateDot state={s?.state ?? null} testId={`section-state-${id}`} />}
        <span className="text-lead text-muted" data-testid="section-summary">
          {isError ? 'The flow could not be read from the server.'
            : stateless ? (s?.summary ?? '')
              : `${stateWord}${s?.summary ? ` · ${s.summary}` : ''}`}
        </span>
      </div>
      {items.length > 0 && (
        <ul data-testid="section-items"
          className="flex flex-col gap-1.5 rounded-card border border-border bg-panel px-3 py-2">
          {items.map((it, i) => <ItemRow key={`${it.code}-${it.target.entity ?? ''}-${i}`} item={it} />)}
        </ul>
      )}
      {/* Waiting: the section is "to check" only because of these defaults. */}
      <AssumptionsCard key={id} items={assumed}
        waiting={s?.state === 'warning' && items.length === 0 && assumed.length > 0} />
      {!stateless && <SectionNotInScope section={id} />}
      {infos.length > 0 && (
        <ul data-testid="section-infos" className="flex flex-col gap-0.5 text-[11px] text-muted">
          {infos.map((it, i) => (
            <li key={`${it.code}-${i}`}>
              {it.message}
              {it.target.entity && <>{' '}<button type="button" data-testid="section-info-open" title={`Open ${it.target.entity} here`}
                onClick={() => openFlowTargetInPlace(it.target)} className="text-link underline underline-offset-2">Open here ›</button></>}
            </li>
          ))}
        </ul>
      )}
      {children}
      {/* GRID-04: the project's grid code, the same control as Expert "Grid code and PCC" */}
      {id === 'connection' && guidedProject && <GridCodeSelect name={guidedProject} />}
      <ExpertOnlyLines section={id} />
      {onNext && (
        <div>
          <NextSectionButton from={id} onNext={onNext} testId={`section-next-${id}`}
            label={open.length > 0 ? 'Continue anyway' : 'Next'} />
        </div>
      )}
    </div>
  )
}

/** The card of a section Guided has no bespoke card for yet: what Expert holds,
 *  and the one way there. Never a silent gap (design §3.5). */
export function GenericSectionCard({ id }: { id: FlowSectionId }) {
  const meta = sectionMeta(id)
  const { flow, section, isError, isPending } = useProjectFlow()
  const setActiveSection = useUIStore(s => s.setActiveSection)
  const gate = useRunGate('all')
  // Section 5's sized assets read the last study's sizes (walkthrough asset-investment 03).
  const sized = useSizedAssets(id === 'assets')
  if (id === 'readiness') {
    return (
      <div data-testid="hub-card-readiness" className="flex flex-col gap-2 rounded border border-border bg-panel p-4">
        {/* The same verdict the Run button uses: blocked only when the server
            would refuse, with the reason by section; gaps that do not block
            show as notes. */}
        {gate.checking ? (
          <p data-testid="readiness-checking" className="text-[12px] text-muted">
            Checking whether the project is ready…
          </p>
        ) : gate.blocked ? (
          <p data-testid="readiness-blocked" className="flex flex-wrap items-center gap-2 text-[12px] text-warn">
            Not ready to run: {gate.reason}
            {gate.blocker && (<>
              <button type="button" data-testid="readiness-open"
                onClick={() => gate.blocker!.code === SITE_LOCATION_CODE ? openSiteAnchor() : openFlowTargetInPlace(gate.blocker!.target)}
                className="inline-flex items-center gap-1 text-link underline underline-offset-2">
                {gate.blocker.code === SITE_LOCATION_CODE ? 'Set latitude and longitude ›' : 'Open here ›'}
              </button>
              <button type="button" data-testid="readiness-open-expert"
                onClick={() => openFlowTarget(gate.blocker!.target)}
                className="text-link underline underline-offset-2">
                Open in Expert ›
              </button>
            </>)}
          </p>
        ) : (
          <p data-testid="readiness-ready" className="text-[12px] text-text">
            {flow ? 'Ready to run.' : 'Not known yet: the readiness could not be read.'}
            {gate.notes.length > 0 && ` ${gate.notes.length} note${gate.notes.length === 1 ? '' : 's'}: ${gate.notes.map(n => n.message).join('; ')}`}
          </p>
        )}
        {/* The one Run of the Guided flow (design §3.3). Blocked, it says why above. */}
        <GoalStudyRun />
        <p className="text-[12px] text-muted">
          Each section's state, in flow order. Open one to see what is left in it.
        </p>
        <ul className="flex flex-col gap-1">
          {(flow?.sections ?? []).filter(s => s.state !== null).map(s => (
            <li key={s.section} className="flex items-center gap-2 text-[12px]">
              <FlowStateDot state={s.state} />
              <button type="button" onClick={() => setActiveSection(s.section)}
                className="text-left text-text hover:text-accent">
                {sectionMeta(s.section).number} {s.label}
              </button>
              <span className="text-muted">
                {countWords(countOpen(s.items))}
              </span>
            </li>
          ))}
        </ul>
      </div>
    )
  }
  const s = section(id)
  if (id === 'commercial') return <CommercialCard />
  return (
    <div data-testid={`hub-card-${id}`} className="flex flex-col gap-3 rounded border border-border bg-panel p-4">
      <SectionHoldings id={id} holds={s?.holds} total={s?.holds_total} pending={isPending} failed={isError}
        deferred={flow?.deferred === true} sized={sized} />
      {id === 'profiles' && <TimeBaseFidelity mode="guided" />}
      {id === 'loads' && <DcLoadCard />}
      {id === 'loads' && <DcLayoutSummary />}
      {id === 'loads' && <LoadSmoothingBlock />}
      {id === 'loads' && <PowerQualityBlock />}
      {id === 'assets' && <BackupAndPowerCard />}
      {id === 'assets' && <DcCoolingPlantBlock />}
      <div>
        <button type="button" data-testid={`section-open-expert-${id}`} onClick={() => openSectionInExpert(id)}
          className="inline-flex items-center gap-1 rounded border border-border px-2.5 py-1 text-[11px] text-muted hover:border-accent hover:text-accent">
          Open {meta.label.toLowerCase()} in Expert ›
        </button>
        {id === 'carriers' && (
          // A unit that turns inputs into a product, entered as rates per tonne. Its form is an Expert panel.
          <button type="button" data-testid="section-add-process-unit"
            // Adding stays an Expert action (GAP03-ADD-1 a); "Back to Carriers & processes" returns.
            onClick={() => withReturnFrom(() => {
              openSectionInExpert(id)
              useUIStore.getState().setCreationItem({ id: PROCESS_UNIT_ITEM.id, label: PROCESS_UNIT_ITEM.label })
            })}
            title="Add a unit that turns inputs into a product; you enter rates per tonne and the efficiencies are worked out"
            className="ml-2 inline-flex items-center gap-1 rounded border border-border px-2.5 py-1 text-[11px] text-muted hover:border-accent hover:text-accent">
            Add a process unit in Expert ›
          </button>
        )}
      </div>
    </div>
  )
}
