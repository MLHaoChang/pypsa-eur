// The study basis (DC chain 40b): Guided's "What this study must meet" and
// Expert's criteria table. Both read the one `basis` of `GET /study-chain`
// through `useStudyBasis`, so they always show the same basis. A stored basis
// that does not validate shows its problem, never the template default.
import type { ReactNode } from 'react'
import { useQuery } from '@tanstack/react-query'
import { studyBasisApi, type StudyBasis, type StudyBasisState, type StudyCriterion } from '../../api/studyChain'
import { useUIStore } from '../../store/uiStore'
import { nk } from '../../utils/queryKeys'
import {
  ASSUMED_TITLE, BASIS_PROBLEM_LEAD, CRITERION_LABEL, CRITERION_ORDER, GRID_ROLE_WORDS,
  PASS_RULE_WORDS, plainSentence, pocText, sourceText, valueText,
} from './studyBasisWords'

/** The query key both views share; invalidate it after any write that moves the basis. */
export const studyBasisKey = (project: string | null) => nk(project, 'study-chain', 'state')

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

function AssumedTag({ testId }: { testId: string }) {
  return (
    <span data-testid={testId} title={ASSUMED_TITLE}
      className="ml-1 text-[10px] uppercase tracking-wide text-muted border border-border rounded px-1">
      assumed
    </span>
  )
}

function BasisState({ state, isError, retry, testId, children }: {
  state: StudyBasisState | undefined, isError: boolean, retry: () => void, testId: string,
  children: (basis: StudyBasis) => ReactNode,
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
        {BASIS_PROBLEM_LEAD}: {state.problem ?? 'no basis was returned'}.
      </p>
    )
  }
  return <>{children(state.basis)}</>
}

/** Guided: the defaults in plain words, each "assumed" while it is a user choice. */
export function StudyBasisCard() {
  const q = useStudyBasis()
  return (
    <section data-testid="study-basis-card" className="flex flex-col gap-1 pt-2 border-t border-border">
      <span className="text-[11px] font-semibold uppercase tracking-wide text-muted">What this study must meet</span>
      <BasisState state={q.data} isError={q.isError} retry={() => void q.refetch()} testId="study-basis-card">
        {basis => (
          <ul className="flex flex-col gap-0.5 text-[12px]">
            {orderedCriteria(basis).map(([id, c]) => (
              <li key={id} data-testid={`study-basis-card-${id}`} title={sourceText(c) || undefined}>
                {plainSentence(id, c)}
                {c.source === 'user_choice' && <AssumedTag testId={`study-basis-card-${id}-assumed`} />}
              </li>
            ))}
            <li data-testid="study-basis-card-boundary" className="text-muted">
              {GRID_ROLE_WORDS[basis.boundary.grid_role] ?? basis.boundary.grid_role}
              {pocText(basis.boundary) && `, connected at ${pocText(basis.boundary)}`}
            </li>
          </ul>
        )}
      </BasisState>
    </section>
  )
}

/** Expert: every criterion with value, unit, pass rule and source, plus the boundary. */
export function StudyBasisTable() {
  const q = useStudyBasis()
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
        {basis => (
          <>
            <table className="w-full text-[11px] border-collapse">
              <thead>
                <tr className="text-left text-muted">
                  <th className="font-normal pr-2">Criterion</th>
                  <th className="font-normal pr-2">Value</th>
                  <th className="font-normal pr-2">Pass rule</th>
                  <th className="font-normal pr-2">Source</th>
                  <th className="font-normal">Citation or note</th>
                </tr>
              </thead>
              <tbody>
                {orderedCriteria(basis).map(([id, c]) => (
                  <tr key={id} data-testid={`study-basis-row-${id}`} className="border-t border-border align-top">
                    <td className="pr-2">
                      {CRITERION_LABEL[id] ?? id}
                      {c.metric && <span className="text-muted"> ({c.metric})</span>}
                    </td>
                    <td className="pr-2 whitespace-nowrap tabular-nums">{valueText(c)}</td>
                    <td className="pr-2 whitespace-nowrap">{PASS_RULE_WORDS[c.pass_rule] ?? c.pass_rule}</td>
                    <td className="pr-2 whitespace-nowrap">
                      {c.source === 'code' ? 'code' : 'user choice'}
                    </td>
                    <td className="text-muted">{sourceText(c)}</td>
                  </tr>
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
            </dl>
          </>
        )}
      </BasisState>
    </div>
  )
}
