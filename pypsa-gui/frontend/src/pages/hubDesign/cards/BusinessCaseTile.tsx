// Guided §10: the business-case headline (DC COH 11b). Its own basis, shown beside the
// investment case and never added to it. A project with no business-case lines (§7 "none")
// shows nothing; a stored report shows NPV and payback or says what is missing.
import { useQuery } from '@tanstack/react-query'
import { businessCaseApi } from '../../../api/businessCase'
import { useUIStore } from '../../../store/uiStore'
import { nk } from '../../../utils/queryKeys'
import { ageingOnce } from '../../results/investment/ageingWords'
import { firstFix, kpiText, KPI_ORDER } from '../../results/investment/businessCaseReport'
import { endValueCarries } from '../../results/investment/financeModel'
import { InfoTip } from '../../../layout/properties/cardKit'
import { figureBasis } from '../../../utils/figureWords'
import { money } from '../../../utils/money'
import { InputsLink } from '../../results/commercialResults'
import { showBusinessCase } from '../../commercial/RevenueModelChoice'

const SHOW = [['project_npv', 'NPV', 'amount'], ['project_npv_without_end_value', 'NPV without end value', 'amount'], ['payback_years', 'Payback from financial close', 'years']] as const
const OUT_OF_DATE = 'Out of date: the inputs or the app’s calculation changed after the last run. Run again to see the figures.'
const FINANCE_REASONS = ['wacc_nominal_missing', 'cost_of_equity_missing']
const BARE = 'project_npv_without_end_value'
const FMT = Object.fromEntries(KPI_ORDER.map(k => [k.key, k.fmt]))

export function BusinessCaseTile() {
  const project = useUIStore(s => s.currentProject)
  const inputs = useQuery({ queryKey: nk(project, 'results', 'business_case', 'inputs'),
                            queryFn: () => businessCaseApi.getInputs() })
  const study = useQuery({ queryKey: nk(project, 'results', 'business_case'),
                           queryFn: () => businessCaseApi.getStudy(),
                           refetchInterval: q => (q.state.data?.status === 'running' ? 2000 : false) })
  const lines = inputs.data?.status === 'not_set' ? [] : inputs.data?.business_case?.inputs.lines ?? []
  if (lines.length === 0) return null
  const running = study.data?.status === 'running'
  const report = running ? null : study.data?.report ?? null
  // A report the inputs have moved past shows no figure, never a stale NPV (rule ag).
  const outOfDate = !!report && study.data?.staleness?.stale === true
  const figure = (key: string, fmt: typeof SHOW[number][2]) => {
    const k = report?.kpis?.[key]
    if (k?.status === 'ok' && k.value != null && key.startsWith('project_npv')) {
      return `${k.value < 0 ? '-' : ''}${money(k.value, report?.currency)}`
    }
    return kpiText(k, FMT[key] ?? fmt, report?.pnl, key)
  }
  // A reason shared by the figures shows once, under the title (rule ab).
  const missing = report ? SHOW.map(([key]) => report.kpis?.[key]).find(k => k && k.status !== 'ok') : undefined
  const allMissing = !!report && SHOW.every(([key]) => report.kpis?.[key]?.status !== 'ok')
  const financeFix = !!missing && (FINANCE_REASONS.includes(missing.reason ?? '')
    || firstFix(report?.kpis ?? {}, report?.pnl)?.place === 'finance')
  const onlyEndValue = endValueCarries(report?.kpis?.project_npv?.value, report?.kpis?.[BARE]?.value)
  const financeLink = <InputsLink block="finance" label="Finance inputs ›" backTo="Business case" testId="hub-results-bc-finance" />
  // E5-21: the ageing sentence once on the card.
  const shown = SHOW.filter(([key]) => key !== BARE || report?.kpis?.[key]?.status === 'ok')
  const figures = ageingOnce(shown.map(([key, , fmt]) => figure(key, fmt)))
  return (
    <div data-testid="hub-results-business-case" className="flex flex-col gap-1.5 rounded border border-border p-3 text-[12px]">
      <span className="font-semibold text-text">Business case</span>
      {running ? (
        <p className="text-muted" data-testid="hub-results-bc-running">Running the business case. Its figures appear here when it finishes.</p>
      ) : outOfDate ? (
        <p className="text-warn" data-testid="hub-results-bc-stale">{OUT_OF_DATE}</p>
      ) : report && allMissing ? (
        <p className="text-muted" data-testid="hub-results-bc-missing">
          {`${kpiText(missing, 'amount', report.pnl, 'project_npv').replace(/\.$/, '')}.`}
          {financeFix && <>{' '}{financeLink}</>}</p>
      ) : report ? (
        <><dl className="grid grid-cols-2 gap-2">
          {shown.map(([key, label], i) => (
            <div key={key} data-testid={`hub-results-bc-${key}`}>
              <dt className="text-muted">{key === BARE ? <InfoTip text={figureBasis('project_npv_no_end_value')}>{label}</InfoTip> : label}</dt>
              <dd className="text-text">{figures[i]}</dd>
              {key === 'project_npv' && onlyEndValue && <dd className="text-muted" data-testid="hub-results-bc-end-value-only">{onlyEndValue}</dd>}
            </div>
          ))}
        </dl>
        {financeFix && <p>{financeLink}</p>}</>
      ) : (
        <p className="text-muted" data-testid="hub-results-bc-none">
          Not run yet. Run it from Show the business case, below.</p>
      )}
      <p className="text-[11px] text-muted" data-testid="hub-results-bc-basis">
        Investment case: two bases, not summed. The business case has its own NPV.</p>
      <button type="button" data-testid="hub-results-bc-show" onClick={() => showBusinessCase('Results')}
        className="self-start text-link underline underline-offset-2">Show the business case ›</button>
    </div>
  )
}
