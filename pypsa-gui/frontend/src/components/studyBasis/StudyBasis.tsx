// The study basis (DC chain 40b): Guided's "What this study must meet" and
// Expert's criteria table. Both read the one `basis` of `GET /study-chain`
// through `useStudyBasis`, so they always show the same basis. A stored basis
// that does not validate shows its problem, never the template default.
import { Fragment, useState, type ReactNode } from 'react'
import { useQuery } from '@tanstack/react-query'
import { studyBasisApi, studyBasisKey, type StudyBasis, type StudyBasisState, type StudyCriterion } from '../../api/studyChain'
import { useUIStore } from '../../store/uiStore'
import { openCfeTarget, openCo2Limit, openGridCodeFromBasis, openReliabilityGoal, openStudyBasis } from '../../layout/flowNavigation'
import { AssumedChip } from '../AssumedChip'
import { BoundaryEditor, CriterionEditor, isOverridable } from './BasisEditors'
import {
  BASIS_PROBLEM_LEAD, CRITERION_LABEL, CRITERION_ORDER, GOAL_CRITERIA, GOALS_ABOVE, GRID_ROLE_WORDS,
  PASS_RULE_WORDS, SEE_FULL_BASIS, gridCodeView, problemText, SOURCE_WORDS, plainSentence, pocText, sourceKind, sourceText, valueText,
} from './studyBasisWords'

/** The query key both views share (`api/studyChain`); invalidate it after any write that moves the basis. */
export { studyBasisKey }

export function useStudyBasis(enabled = true) {
  const project = useUIStore(s => s.currentProject)
  return useQuery<StudyBasisState>({
    queryKey: studyBasisKey(project),
    queryFn: () => studyBasisApi.get(project as string),
    enabled: enabled && !!project,
  })
}

/** The criteria in `CRITERION_ORDER`, then any the app does not know yet. */
function orderedCriteria(basis: StudyBasis): [string, StudyCriterion][] {
  const known = CRITERION_ORDER.filter(id => id in basis.criteria)
  const rest = Object.keys(basis.criteria).filter(id => !(CRITERION_ORDER as readonly string[]).includes(id))
  return [...known, ...rest].map(id => [id, basis.criteria[id]])
}

function BasisState({ state, isError, retry, testId, children }: {
  state: StudyBasisState | undefined, isError: boolean, retry: () => void, testId: string,
  children: (basis: StudyBasis, isDefault: boolean) => ReactNode,
}) {
  if (isError) {
    return (
      <p className="text-[11px] text-danger" data-testid={`${testId}-error`}>
        {BASIS_PROBLEM_LEAD}: the study chain did not answer.{' '}
        <button type="button" onClick={retry} className="underline hover:text-accent">Try again</button>
      </p>
    )
  }
  if (!state) return <p className="text-[11px] text-muted" data-testid={`${testId}-loading`}>Loading the study basis…</p>
  if (!state.basis) {
    return (
      <p className="text-[11px] text-danger" data-testid={`${testId}-problem`}>
        {problemText(state.problem)}
      </p>
    )
  }
  return <>{children(state.basis, state.default)}</>
}

/** Guided: the criteria the Goal card's fields above do not set, in plain words,
 *  each "Assumed" while it is a user choice, and a link to Expert's full table. */
/** The Goal card's study-basis heading, which the Back pill names after "See the full study basis ›". */
export const STUDY_BASIS_CARD_TITLE = 'What this study must meet'

export function StudyBasisCard() {
  const q = useStudyBasis()
  return (
    <section data-testid="study-basis-card" className="flex flex-col gap-1 pt-2 border-t border-border">
      <span className="text-[11px] font-semibold uppercase tracking-wide text-muted">{STUDY_BASIS_CARD_TITLE}</span>
      <BasisState state={q.data} isError={q.isError} retry={() => void q.refetch()} testId="study-basis-card">
        {basis => {
          const rows = orderedCriteria(basis)
          return (
            <ul className="flex flex-col gap-0.5 text-[12px]">
              {rows.filter(([id]) => !GOAL_CRITERIA.includes(id)).map(([id, c]) => (
                <li key={id} data-testid={`study-basis-card-${id}`} className="flex flex-wrap items-baseline gap-x-1">
                  <span>{plainSentence(id, c)}</span>
                  {/* A value the person set is no longer assumed (UX 43). */}
                  {c.source === 'user_choice' && !(q.data?.overridden ?? []).includes(id)
                    && <AssumedChip bare testId={`study-basis-card-${id}-assumed`} />}
                </li>
              ))}
              {rows.some(([id]) => GOAL_CRITERIA.includes(id)) && (
                <li data-testid="study-basis-card-goals">{GOALS_ABOVE}</li>
              )}
              <li data-testid="study-basis-card-boundary" className="text-muted">
                {`${GRID_ROLE_WORDS[basis.boundary.grid_role] ?? basis.boundary.grid_role}.`}
                {pocText(basis.boundary) && ` Point of connection: ${pocText(basis.boundary)}.`}
              </li>
            </ul>
          )
        }}
      </BasisState>
      <button type="button" data-testid="study-basis-card-open" onClick={() => openStudyBasis(STUDY_BASIS_CARD_TITLE)}
        className="self-start text-[12px] text-accent hover:underline">
        {SEE_FULL_BASIS} ›
      </button>
    </section>
  )
}

function SourceCell({ id, c, isDefault, overridden, held }: {
  id: string, c: StudyCriterion, isDefault: boolean, overridden: readonly string[],
  held: Readonly<Record<string, string>>,
}) {
  const kind = sourceKind(id, c, isDefault, overridden, held)
  if (kind === 'goal') {
    return (
      <button type="button" data-testid={`study-basis-row-${id}-goal`} onClick={id === 'co2' ? openCo2Limit : id === 'cfe' ? openCfeTarget : openReliabilityGoal}
        className="text-accent hover:underline text-left">{SOURCE_WORDS.goal} ›</button>
    )
  }
  return (
    <span className="inline-flex flex-wrap items-baseline gap-x-1 gap-y-0.5">
      {SOURCE_WORDS[kind]}
      {(kind === 'default' || (id in held && c.source === 'user_choice')) && (
        <AssumedChip bare testId={`study-basis-row-${id}-assumed`} />
      )}
    </span>
  )
}

/** Expert: every criterion with value, pass rule, source and its cite or note, plus the boundary.
 *  An editor overrides a criterion with why, or changes the boundary (40b S2b). */
export function StudyBasisTable() {
  const q = useStudyBasis()
  const readOnly = useUIStore(s => s.readOnly)
  const [editing, setEditing] = useState<string | null>(null)
  const [editingBoundary, setEditingBoundary] = useState(false)
  const overridden = q.data?.overridden ?? []
  const defaults = q.data?.defaults ?? {}
  const { held, setAside, notes: codeNotes } = gridCodeView(q.data)
  return (
    <div data-testid="study-basis-table" className="flex flex-col gap-2">
      <span className="text-[10px] font-semibold uppercase tracking-wide text-muted">
        Study basis
        {q.data?.basis && (
          <span data-testid="study-basis-origin" className="ml-2 normal-case font-normal">
            {q.data.default ? '(template default)' : '(stored for this project)'}
          </span>
        )}
      </span>
      <BasisState state={q.data} isError={q.isError} retry={() => void q.refetch()} testId="study-basis-table">
        {(basis, isDefault) => (
          <>
            <table className="w-full table-fixed text-[11px] border-collapse">
              <colgroup>
                <col className="w-[22%]" /><col className="w-[11%]" /><col className="w-[12%]" />
                <col className="w-[16%]" /><col /><col className="w-[3.5rem]" />
              </colgroup>
              <thead>
                <tr className="text-left text-muted">
                  <th className="font-normal pr-2">Criterion</th>
                  <th className="font-normal pr-2">Value</th>
                  <th className="font-normal pr-2">Pass rule</th>
                  <th className="font-normal pr-2">Source</th>
                  <th className="font-normal">Citation or note</th>
                  <th><span className="sr-only">Change</span></th>
                </tr>
              </thead>
              <tbody>
                {orderedCriteria(basis).map(([id, c]) => (
                  <Fragment key={id}>
                  <tr data-testid={`study-basis-row-${id}`} className="border-t border-border align-top">
                    <td className="pr-2">
                      {CRITERION_LABEL[id] ?? id}
                      {c.metric && !GOAL_CRITERIA.includes(id) && <span className="text-muted"> ({c.metric})</span>}
                    </td>
                    <td className="pr-2 tabular-nums">{valueText(c)}</td>
                    <td className="pr-2">{PASS_RULE_WORDS[c.pass_rule] ?? c.pass_rule}</td>
                    <td className="pr-2"><SourceCell id={id} c={c} isDefault={isDefault} overridden={overridden} held={held} /></td>
                    <td className="text-muted">
                      <div data-testid={`study-basis-row-${id}-note`}>{sourceText(c)}</div>
                      {defaults[id] && (
                        // What the override departs from, plain in the table (UX 43).
                        <div className="truncate" data-testid={`study-basis-row-${id}-departs`}>
                          Template default: {valueText(defaults[id])}
                        </div>
                      )}
                      {id in held && (
                        // The row offers no Change, so it says where the value is changed (UX 44).
                        <button type="button" data-testid={`study-basis-row-${id}-grid-code`}
                          onClick={openGridCodeFromBasis}
                          className="block text-left text-accent hover:underline">Change the grid code in Grid connection ›</button>
                      )}
                      {setAside[id] && (
                        <div data-testid={`study-basis-row-${id}-set-aside`}>
                          Your value {valueText(setAside[id])} is set aside while the grid code sets this limit.
                        </div>
                      )}
                      {codeNotes[id] && (
                        <div data-testid={`study-basis-row-${id}-code-note`}>
                          {codeNotes[id].charAt(0).toUpperCase() + codeNotes[id].slice(1)}
                        </div>
                      )}
                    </td>
                    <td className="text-right">
                      {!readOnly && isOverridable(id) && !(id in held) && editing !== id && (
                        <button type="button" data-testid={`study-basis-row-${id}-change`}
                          aria-label={`Change ${CRITERION_LABEL[id] ?? id}`}
                          className="text-accent hover:underline" onClick={() => setEditing(id)}>Change</button>
                      )}
                    </td>
                  </tr>
                  {editing === id && (
                    <tr data-testid={`study-basis-row-${id}-editor`}>
                      <td colSpan={6}><CriterionEditor id={id} c={c} overridden={overridden.includes(id)}
                        onClose={() => setEditing(null)} /></td>
                    </tr>
                  )}
                  </Fragment>
                ))}
              </tbody>
            </table>
            <dl data-testid="study-basis-boundary" className="grid grid-cols-[max-content_1fr] gap-x-3 gap-y-0.5 text-[11px]">
              <dt className="text-muted">Point of connection</dt>
              <dd data-testid="study-basis-boundary-poc">{pocText(basis.boundary) ?? 'not named'}</dd>
              <dt className="text-muted">Assets in the model</dt>
              <dd data-testid="study-basis-boundary-in">{basis.boundary.assets_in.join('; ') || 'none listed'}</dd>
              <dt className="text-muted">Assets left out</dt>
              <dd data-testid="study-basis-boundary-out">{basis.boundary.assets_out.join('; ') || 'none listed'}</dd>
              <dt className="text-muted">Grid role</dt>
              <dd data-testid="study-basis-boundary-role">{GRID_ROLE_WORDS[basis.boundary.grid_role] ?? basis.boundary.grid_role}</dd>
              {basis.boundary.note && (
                <>
                  <dt className="text-muted">Why</dt>
                  <dd data-testid="study-basis-boundary-note">{basis.boundary.note}</dd>
                </>
              )}
            </dl>
            {!readOnly && (editingBoundary
              ? <BoundaryEditor boundary={basis.boundary} onClose={() => setEditingBoundary(false)} />
              : (
                <button type="button" data-testid="study-basis-boundary-change"
                  className="self-start text-[11px] text-accent hover:underline"
                  onClick={() => setEditingBoundary(true)}>Change the boundary</button>
              ))}
          </>
        )}
      </BasisState>
    </div>
  )
}
