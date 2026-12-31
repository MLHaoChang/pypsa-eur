import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import toast from 'react-hot-toast'
import { sharedRow, useSharedGoal } from '../hooks/useSharedGoal'
import { useDesignGoalStore } from '../store/designGoalStore'
import { IntegratedGoalCard } from './hubDesign/IntegratedCards'
import { Plus, Trash2, AlertCircle, Leaf, ArrowRight, Pencil } from 'lucide-react'
import { simulationApi } from '../api/simulation'
import StressScenarioEditor from './results/StressScenarioEditor'
import { ensTargetWarning, RESERVE_MARGIN_CAVEAT } from './results/adequacy'
import { networkApi } from '../api/network'
import type { SolverConfig } from '../api/types'
import { useUIStore } from '../store/uiStore'
import { openSectionInExpert, showResultsTab } from '../layout/flowNavigation'
import { nk } from '../utils/queryKeys'
import { errorText } from '../utils/errorText'
import type { ReliabilityGoal } from '../api/flow'
import {
  goalPatchFromEdits, invalidateReliabilityGoal, useReliabilityGoal, type GoalEdits,
} from '../hooks/useReliabilityGoal'
import { ReliabilityGoalEditor } from '../components/reliabilityGoal/ReliabilityGoalEditor'
import { invalidateNetworkQueries } from '../utils/projectActions'
import { PageHeader } from '../components/PageKit'
import { ConfirmDialog } from '../components/ConfirmDialog'
import CarrierSelect from '../components/CarrierSelect'
import { ROLLING_WORDS } from './solver/rollingWords'
import GlobalConstraintForm, { NEW_CONSTRAINT, type GlobalConstraintRow } from './solver/GlobalConstraintForm'
import { OffGridConstraints } from './solver/OffGridConstraints'
import { OperatingReserveBlock } from './solver/OperatingReserveBlock'
import { ScucSettings } from './solver/ScucSettings'
import { ContingencySettings } from './solver/ContingencySettings'
import { ScopeCards } from '../components/flowScope/ScopeCards'
import { useLoadFlowOn, useN1On } from '../components/flowScope/useFlowScope'
import { ScopeGate } from '../components/flowScope/ScopeGate'
import { takeImprovePrefill, useImprovePrefillStore } from './hubDesign/improvePrefill'
import { StudyBasisTable } from '../components/studyBasis/StudyBasis'
import { hasStudyChain } from './scenarioBundle/bundleWords'
import { useHubTemplate } from './hubDesign/useHubData'

// Two-tier UI: a "common" form per-solver covering ~6 parameters most users
// touch, and an "advanced" key:value table that flows straight into
// solver_options (a free-form dict the backend forwards verbatim to
// linopy/PyPSA). Adding a niche parameter never needs a code change — the user
// just types the option name into the Advanced table.

type Solver = 'highs' | 'gurobi' | 'glpk' | 'cplex' | 'scip' | 'cbc'

interface ParamSpec {
  key: string
  label: string
  kind: 'number' | 'select' | 'string'
  options?: string[]   // for select
  step?: number        // for number
  min?: number
  hint?: string
}

// HiGHS option keys: lowercase_with_underscores. Gurobi: PascalCase. Both
// follow each project's documented convention so paste-from-docs works.
const COMMON_PARAMS: Record<Solver, ParamSpec[]> = {
  highs: [
    { key: 'time_limit',   label: 'Time limit (s)',     kind: 'number', step: 1, min: 0,
      hint: 'Wall-clock cap; 0 disables.' },
    { key: 'mip_rel_gap',  label: 'MIP rel. gap',       kind: 'number', step: 0.001, min: 0,
      hint: 'Relative optimality gap for MIPs (0.01 = 1%).' },
    { key: 'threads',      label: 'Threads',            kind: 'number', step: 1, min: 0,
      hint: '0 = use all cores.' },
    { key: 'parallel',     label: 'Parallel',           kind: 'select',
      options: ['choose', 'on', 'off'] },
    { key: 'presolve',     label: 'Presolve',           kind: 'select',
      options: ['choose', 'on', 'off'],
      hint: 'Has no effect where decisions are whole numbers.' },
    { key: 'solver',       label: 'LP/MIP solver',      kind: 'select',
      options: ['choose', 'simplex', 'ipm', 'pdlp'] },
    // HiGHS's native objective-scaling option. Takes a base-10 EXPONENT
    // integer (default 0 = no scaling, -6 = scale costs by 1e-6).
    // Distinct from the GUI's "Objective scaling" section above, which
    // multiplies linopy's objective by a float factor at the PyPSA layer.
    // HiGHS prints a "Consider … user_objective_scale option to -N"
    // suggestion when its preprocessor detects a wide coefficient range.
    { key: 'user_objective_scale', label: 'HiGHS user_objective_scale', kind: 'number', step: 1,
      hint: 'INTEGER base-10 exponent (default 0 = no scaling). HiGHS multiplies costs by 10^N internally. ' +
            'Set e.g. -6 when HiGHS emits "Problem has some excessively large costs" warnings. ' +
            'Distinct from the GUI\'s float-multiplier "Objective scaling" above — both are valid; use one OR the other.' },
    { key: 'output_flag',  label: 'Verbose log',        kind: 'select',
      options: ['true', 'false'],
      hint: 'Stream HiGHS internal log lines into the bottom panel.' },
  ],
  gurobi: [
    { key: 'TimeLimit',    label: 'Time limit (s)',     kind: 'number', step: 1, min: 0 },
    { key: 'MIPGap',       label: 'MIP rel. gap',       kind: 'number', step: 0.001, min: 0 },
    { key: 'Threads',      label: 'Threads',            kind: 'number', step: 1, min: 0,
      hint: '0 = use all cores.' },
    { key: 'Method',       label: 'LP method',          kind: 'select',
      options: ['-1', '0', '1', '2', '3', '4'],
      hint: '−1 auto · 0 primal · 1 dual · 2 barrier · 3 concurrent · 4 deterministic concurrent' },
    { key: 'Presolve',     label: 'Presolve',           kind: 'select',
      options: ['-1', '0', '1', '2'],
      hint: '−1 auto · 0 off · 1 conservative · 2 aggressive' },
    { key: 'Crossover',    label: 'Crossover',          kind: 'select',
      options: ['-1', '0', '1', '2', '3', '4'],
      hint: '−1 auto · 0 disable · 1–4 strategies (after barrier).' },
    { key: 'NumericFocus', label: 'Numeric focus',      kind: 'select',
      options: ['0', '1', '2', '3'],
      hint: 'Higher = more conservative numerics, slower but more stable.' },
  ],
  glpk: [
    { key: 'tmlim',  label: 'Time limit (s)', kind: 'number', step: 1, min: 0 },
    { key: 'msglev', label: 'Log level',      kind: 'select', options: ['0', '1', '2', '3'] },
  ],
  cplex: [
    { key: 'timelimit',         label: 'Time limit (s)', kind: 'number', step: 1, min: 0 },
    { key: 'mip.tolerances.mipgap', label: 'MIP rel. gap', kind: 'number', step: 0.001, min: 0 },
    { key: 'threads',           label: 'Threads',        kind: 'number', step: 1, min: 0 },
  ],
  scip: [
    { key: 'limits/time', label: 'Time limit (s)', kind: 'number', step: 1, min: 0 },
    { key: 'limits/gap',  label: 'MIP rel. gap',   kind: 'number', step: 0.001, min: 0 },
  ],
  cbc: [
    { key: 'seconds',  label: 'Time limit (s)', kind: 'number', step: 1, min: 0 },
    { key: 'ratioGap', label: 'MIP rel. gap',   kind: 'number', step: 0.001, min: 0 },
  ],
}

// MODE_DESCRIPTIONS used to surface the "lopf vs pf" picker in the UI. The
// `pf` standalone mode was removed: AC power flow is now exclusively a Stage 2
// chain after LOPF (see the General tab → AC PF section). The backend still
// accepts mode='pf' for compatibility but the frontend coerces any legacy
// 'pf' value to 'lopf' on draft hydration.

// Coerce form text → typed value. We keep the input free-text but persist
// numbers as numbers / booleans as booleans so the backend doesn't have to
// guess. Empty string means "unset" — drop the key entirely.
function coerceValue(raw: string, kind: ParamSpec['kind']): number | string | boolean | null {
  if (raw === '' || raw === undefined) return null
  if (kind === 'number') {
    const n = Number(raw)
    return Number.isFinite(n) ? n : null
  }
  if (raw === 'true') return true
  if (raw === 'false') return false
  return raw
}

/** The stress conditions (the registry the B/C sweep reads): the same editor
 *  Guided's Goal card mounts, owned by Reliability › Stress conditions & FMEA
 *  (W4a), so out of scope it gives way to adding that sub-option. */
export function StressConditionsSection({ project }: { project: string | null }) {
  return (
    <section className="border border-border rounded" data-testid="solver-stress">
      <div className="px-3 py-1.5 border-b border-border bg-panel text-[10px] font-semibold uppercase tracking-wide text-muted">
        Stress conditions
      </div>
      <div className="p-3">
        <ScopeGate card="reliability" option="stress" testId="solver-stress-scope">
          <StressScenarioEditor project={project} />
        </ScopeGate>
      </div>
    </section>
  )
}

/** The line above Save while an Improve card's change is unsaved. A goal
 *  change says it is the project's goal for every study, not one run (GK B3
 *  on #1757). */
export function improveFillText(f: { title: string; voll: boolean; goal: boolean }): string {
  const what = f.voll && f.goal ? 'the value of lost load and the reliability goal'
    : f.voll ? 'the value of lost load' : 'the reliability goal'
  const head = `Not saved yet: ${what} filled in from the Improve card (${f.title}).`
  return f.goal
    ? `${head} Saving changes the project's goal for every study, not only the next run. Then run the study again in Results › Adequacy. Or Revert.`
    : `${head} Save settings to keep it, or Revert.`
}

/** The tag on a block whose value an Improve card filled in, unsaved. */
function NotSavedYet({ testId }: { testId: string }) {
  return <span data-testid={testId} className="ml-2 normal-case tracking-normal font-normal text-warn">Not saved yet</span>
}

export default function SolverSettings() {
  const qc = useQueryClient()
  const currentProject = useUIStore(s => s.currentProject)
  const { data: cfg } = useQuery({ queryKey: nk(currentProject, 'solverConfig'), queryFn: simulationApi.getSolverConfig })
  // DC chain 40b: the study basis table shows on a study-chain template only.
  const studyChain = hasStudyChain(useHubTemplate().template?.id)
  const { data: solvers } = useQuery({ queryKey: ['checkSolvers'], queryFn: simulationApi.checkSolvers })
  const [draft, setDraft] = useState<SolverConfig | null>(null)
  // The reliability goal's editor (W3b-R): what was typed, per field. Valid
  // edits go into the draft at once; Save sends only what changed.
  const { goal } = useReliabilityGoal()
  const [goalEdits, setGoalEdits] = useState<GoalEdits>({})
  const goalError = goalPatchFromEdits(goalEdits).error
  const [offGridError, setOffGridError] = useState<string | null>(null)
  const [reserveError, setReserveError] = useState<string | null>(null)
  const [scucError, setScucError] = useState<string | null>(null)
  const [contingencyError, setContingencyError] = useState<string | null>(null)
  const saveBlock = goalError ?? offGridError ?? reserveError ?? scucError ?? contingencyError
  // Snapshot of `cfg` at the moment `draft` was hydrated. Used at Save
  // time to compute a DIFF — we send only the fields the user actually
  // changed in this form, never the unchanged ones. Without this, Save
  // ships the entire `draft` (which is stale for any field edited via a
  // sibling page like ModelHorizon's per-period load scalers / CAPEX
  // budget / auto-discount toggle): the backend's PUT then overwrites
  // those sibling-page edits with the stale draft values, silently
  // reverting them.
  const baselineRef = useRef<SolverConfig | null>(null)

  // Load flow's on/off is the scope's (W4b), written by the scope cards; the
  // draft is hydrated once, so the live value comes from the scope.
  const loadFlowOn = useLoadFlowOn(!!cfg?.run_ac_pf_after_lopf)
  const n1On = useN1On(!!cfg?.sclopf)

  // Hydrate the form from the backend once. We don't useEffect on every cfg
  // refetch because that would clobber the user's in-progress edits if a
  // background poll happens to land mid-typing.
  // Legacy `pf` mode (standalone AC PF run) was removed from the UI — coerce
  // to `lopf` on hydration so projects saved with the old value still load.
  // Backend still accepts mode='pf' for backwards compat (see solver_service)
  // but the user can no longer reach it from the form.
  useEffect(() => {
    if (cfg && draft === null) {
      const next = { ...cfg } as SolverConfig
      if ((next.mode as string) === 'pf') next.mode = 'lopf'
      setDraft(next)
      // Capture baseline alongside draft so the Save diff has a stable
      // reference point. Cloned via JSON to detach nested objects
      // (solver_options, load_scalers_by_carrier, capex_budget_per_period)
      // from the cfg cache — otherwise mutations on draft's nested fields
      // would also mutate baselineRef and the diff would always be empty.
      baselineRef.current = JSON.parse(JSON.stringify(next))
    }
  }, [cfg, draft])

  const save = useMutation({
    mutationFn: async (next: SolverConfig) => {
      const body = solverSettingsSaveBody(next, baselineRef.current)
      // Nothing changed in this form — skip the PUT entirely. The
      // onSuccess handler renders a distinct "no changes" toast so
      // the user isn't misled into thinking unmodified fields were
      // re-persisted.
      if (body === null) {
        return { savedNext: next, noOp: true }
      }
      await simulationApi.updateSolverConfig(body)
      return { savedNext: next, noOp: false }
    },
    onSuccess: ({ savedNext, noOp }) => {
      // Advance baseline so the next Save's diff is computed against
      // what we just persisted (or, on no-op, the same snapshot).
      baselineRef.current = JSON.parse(JSON.stringify(savedNext))
      qc.invalidateQueries({ queryKey: nk(useUIStore.getState().currentProject, 'solverConfig') })
      // Guided's Goal card and every Results study read the goal (W3b-R).
      invalidateReliabilityGoal(qc, useUIStore.getState().currentProject)
      setGoalEdits({})
      setImproveFill(f => (f?.goal && !noOp ? { ...f, saved: true } : null))
      if (noOp) {
        toast('No changes to save', { icon: 'ℹ️' })
      } else {
        toast.success('Solver settings saved')
      }
    },
    onError: (e) => toast.error(errorText(e, 'Could not save solver settings')),
  })

  // Pre-run validation lives in the dedicated Issues panel — opened via
  // the sidebar's "Issues" entry or the CTA at the bottom of this tab.
  // Keeping a single source-of-truth panel avoids two parallel "Validate"
  // buttons that could disagree about freshness.
  const setSlidePanel = useUIStore(s => s.setSlidePanel)

  const solver = (draft?.solver_name ?? 'highs') as Solver
  const commonSpec = COMMON_PARAMS[solver] ?? []
  const opts = (draft?.solver_options ?? {}) as Record<string, unknown>

  // Advanced keys = options NOT covered by the common form. Stored as parallel
  // arrays so React keeps focus while the user types into a key field.
  const commonKeys = useMemo(() => new Set(commonSpec.map(s => s.key)), [commonSpec])
  const advancedEntries = useMemo<Array<[string, unknown]>>(
    () => Object.entries(opts).filter(([k]) => !commonKeys.has(k)),
    [opts, commonKeys],
  )

  // Tab state must live ABOVE the early-return guard, otherwise React sees
  // a different hook count on the loading → loaded transition and throws
  // "Rendered more hooks than during the previous render". All hooks first,
  // then the loading check.
  // Tab grouping reflects the user-facing mental model:
  //   • General  — solve strategy, AC PF chaining, clustering, and a CTA
  //                opening the Issues panel for pre-run validation.
  //   • Solver   — solver-specific knobs: pick a solver, tune its common
  //                options, presolve, raw solver_options table.
  //   • Dispatch — operational choices: Unit Commitment + economic
  //                assumptions (discount, lifetime, CO2 price).
  //   • Network  — physical-network choices: transmission losses, VOLL load
  //                shedding, N-1 SCLOPF.
  //   • Add. Constraints — global LP constraints (CO2 cap, etc).
  //   • Integrated design — its goal, saved by itself.
  type Tab = 'general' | 'solver' | 'dispatch' | 'network' | 'constraints' | 'design_goal'
  const [tab, setTab] = useState<Tab>('general')
  // A link from Assets or Economics asks for the Economic assumptions block: open
  // its tab, then scroll to it once it is on screen.
  const blockRequest = useUIStore(s => s.solverBlockRequest)
  const clearBlockRequest = useUIStore(s => s.clearSolverBlockRequest)
  const shared = useSharedGoal()
  // Guided has that goal as a card of its own, and nothing has a goal without a project.
  const uiMode = useUIStore(s => s.uiMode)
  const openProject = useUIStore(s => s.currentProject)
  const hasDesignGoal = uiMode === 'expert' && openProject != null
  useEffect(() => {
    const asksGoal = blockRequest === 'goal' || blockRequest === 'co2'
    if (!blockRequest || !draft || (asksGoal && shared.reading)) return
    // A value that the goal of the integrated design holds too is edited there.
    // Not so with a goal that an Improve card filled in: that is still typed here.
    const typedHere = Object.keys(goalEdits).length > 0 || !!useImprovePrefillStore.getState().prefill?.goal
    const row = typedHere ? null : sharedRow(blockRequest, shared)
    if (hasDesignGoal && (row || blockRequest === 'design_goal')) {
      // The card itself shows and focuses the target it is asked for.
      if (row) useDesignGoalStore.getState().ask(row)
      setTab('design_goal')
      clearBlockRequest()
      return
    }
    const [want, target] = blockRequest === 'sclopf'
      ? ['network', 'solver-sclopf-panel'] as const
      : blockRequest === 'offgrid'
      ? ['network', 'solver-offgrid-constraints'] as const
      : blockRequest === 'reserve'
      ? ['dispatch', 'solver-operating-reserve'] as const
      : blockRequest === 'island'
      ? ['network', 'solver-island-constraints'] as const
      : asksGoal || blockRequest === 'reliability' || blockRequest === 'design_goal'
        ? ['network', 'solver-reliability-goal'] as const
      : blockRequest === 'scuc'
        ? ['network', 'solver-scuc'] as const
      : blockRequest === 'basis'
        ? ['network', 'solver-study-basis'] as const
      : blockRequest === 'cfe'
        ? ['network', 'solver-goal-cfe'] as const
      : blockRequest === 'voll'
        ? ['network', 'solver-voll'] as const
        : blockRequest === 'strategy'
          ? ['general', 'solver-solve-strategy'] as const
          : ['dispatch', 'solver-economic-assumptions'] as const
    if (tab !== want) { setTab(want); return }
    const el = document.getElementById(target)
    el?.scrollIntoView({ block: 'center' })
    if (blockRequest === 'island' || blockRequest === 'cfe') el?.focus()
    clearBlockRequest()
  }, [blockRequest, draft, tab, clearBlockRequest, shared.reading, shared.shortfall, shared.co2, goalEdits, hasDesignGoal])
  // "Switch it under What the Run computes › N-1 security" (or › Load flow): the
  // General tab, scrolled to that scope cards' row.
  const [showScopeRow, setShowScopeRow] = useState<'n1_sclopf' | 'load_flow' | null>(null)
  useEffect(() => {
    if (!showScopeRow) return
    if (tab !== 'general') { setTab('general'); return }
    document.querySelector(`[data-testid="expert-scope-cards-row-grid-${showScopeRow}"]`)
      ?.scrollIntoView({ block: 'center' })
    setShowScopeRow(null)
  }, [showScopeRow, tab])

  // Template-e2e 22 (IMPROVE-MANUAL-1): an Improve card's "Open in Expert"
  // hands over a VOLL or goal value, once, for this project. It goes into the
  // draft, unsaved; the fields say so until Save or Revert, and leaving
  // without saving says it was not saved (UX 2 S1 condition 2).
  const prefillPending = useImprovePrefillStore(s => !!s.prefill && (!!s.prefill.goal || s.prefill.voll !== undefined))
  // `saved`: a goal change was saved; the line then points to running the
  // study again (GK B3 on #1757), and nothing is left unsaved.
  const [improveFill, setImproveFill] = useState<{ title: string; voll: boolean; goal: boolean; saved?: boolean } | null>(null)
  useEffect(() => {
    if (!prefillPending || !draft) return
    const got = takeImprovePrefill(currentProject, 'solver')
    if (!got) return
    const voll = got.voll
    if (voll !== undefined) setDraft(d => (d ? { ...d, voll } : d))
    if (got.goal) {
      const next = { ...goalEdits, ...got.goal }
      setGoalEdits(next)
      const { patch: p, error } = goalPatchFromEdits(next)
      if (!error) setDraft(d => (d ? { ...d, ...p } : d))
    }
    setImproveFill({ title: got.title, voll: got.voll !== undefined, goal: !!got.goal })
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [prefillPending, draft === null, currentProject])
  const unsavedFill = useRef(improveFill)
  unsavedFill.current = improveFill
  useEffect(() => () => {
    if (unsavedFill.current && !unsavedFill.current.saved) toast(`Not saved: the change from the Improve card (${unsavedFill.current.title}).`, { icon: 'ℹ️' })
  }, [])

  if (!draft) return <div className="p-6 text-muted text-xs">Loading…</div>

  function patch(partial: Partial<SolverConfig>) {
    setDraft(prev => prev ? { ...prev, ...partial } : prev)
  }
  function setOption(key: string, value: number | string | boolean | null) {
    setDraft(prev => {
      if (!prev) return prev
      const next = { ...(prev.solver_options ?? {}) } as Record<string, unknown>
      if (value === null) delete next[key]
      else next[key] = value
      return { ...prev, solver_options: next }
    })
  }
  function renameAdvancedKey(oldKey: string, newKey: string) {
    setDraft(prev => {
      if (!prev) return prev
      const next = { ...(prev.solver_options ?? {}) } as Record<string, unknown>
      const v = next[oldKey]
      delete next[oldKey]
      if (newKey) next[newKey] = v
      return { ...prev, solver_options: next }
    })
  }

  // Save stays outside the tab body so the user never has to scroll to find
  // it, regardless of which topic they're currently editing. (Tab state is
  // declared above the early return — required by React's hook rules.)
  const tabs: { id: Tab; label: string }[] = [
    { id: 'general',     label: 'General' },
    { id: 'solver',      label: 'Solver' },
    { id: 'dispatch',    label: 'Dispatch' },
    { id: 'network',     label: 'Network' },
    { id: 'constraints', label: 'Add. Constraints' },
    ...hasDesignGoal ? [{ id: 'design_goal' as const, label: 'Integrated design' }] : [],
  ]

  return (
    <div className="flex flex-col h-full text-sm">
      <PageHeader
        title="Solver settings"
        subtitle="Pick how PyPSA builds and solves the optimization model — backend, optimization mode, physics, and forwarded solver options."
      />
      {/* Sticky tab bar — keeps the section selector visible while the user
          scrolls within a tall section like Constraints or SCLOPF. */}
      <div className="flex border-b border-border bg-bg sticky top-0 z-10">
        {tabs.map(t => (
          <button key={t.id} onClick={() => setTab(t.id)}
            className={`px-3 py-2 text-xs font-medium border-b-2 transition-colors ${
              tab === t.id
                ? 'border-accent text-accent'
                : 'border-transparent text-muted hover:text-text'
            }`}>
            {t.label}
          </button>
        ))}
      </div>

      <div className="flex flex-col gap-5 px-8 py-5 overflow-y-auto flex-1">
      {tab === 'general' && <>
      <p className="text-[11px] text-muted -mb-2 leading-relaxed">
        Solve strategy, AC PF chaining, and clustering. Pre-run validation
        moved to the <span className="font-medium text-text">Issues</span> panel.
        Solver-specific knobs (HiGHS / Gurobi options, presolve, raw <code>solver_options</code>)
        live under the <span className="font-medium text-text">Solver</span> tab.
      </p>

      {/* Section 8's first decision (W4a): the work cards the Run computes,
          the same component Guided and the Builder mount. */}
      <ScopeCards testId="expert-scope-cards" />

      {/* ── Clustering ─────────────────────────────────────── */}
      <ClusteringSection />

      {/* ── Solve strategy: full vs rolling-horizon ──────────────────── */}
      {/* PyPSA's `optimize_with_rolling_horizon` splits the snapshot index into
          windows of `rolling_horizon` snapshots, each LP solved sequentially
          with `rolling_overlap` snapshots of overlap to carry SoC across.
          Recommended for problems where the full LP is too large for memory
          (typically > ~1000 snapshots × > ~100 buses).
          Incompatible with SCLOPF and Load flow — backend validation
          rejects those combinations. */}
      <section id="solver-solve-strategy">
        <h3 className="text-h3 font-semibold text-text tracking-[-0.005em] mb-2.5">Solve strategy</h3>
        <div className="space-y-1">
          <label className="flex items-center gap-2 cursor-pointer">
            <input
              type="radio"
              name="solve_strategy"
              value="full"
              checked={(draft.solve_strategy ?? 'full') === 'full'}
              onChange={() => patch({ solve_strategy: 'full' })}
              className="accent-accent"
            />
            <span className="text-xs text-text">Full LP (one optimisation over all snapshots)</span>
          </label>
          <label className="flex items-center gap-2 cursor-pointer">
            <input
              type="radio"
              name="solve_strategy"
              value="rolling"
              checked={draft.solve_strategy === 'rolling'}
              onChange={() => patch({ solve_strategy: 'rolling' })}
              className="accent-accent"
            />
            <span className="text-xs text-text">Rolling horizon (chunked)</span>
          </label>
          <label className="flex items-center gap-2 cursor-pointer">
            <input
              type="radio"
              name="solve_strategy"
              value="myopic"
              checked={draft.solve_strategy === 'myopic'}
              onChange={() => patch({ solve_strategy: 'myopic' })}
              className="accent-accent"
              disabled={!draft.multi_investment_periods}
            />
            <span className={`text-xs ${draft.multi_investment_periods ? 'text-text' : 'text-muted'}`}>
              Myopic foresight (per-period capacity expansion)
              {!draft.multi_investment_periods && (
                <span className="ml-2 text-[10px] text-muted">— requires multi-investment periods</span>
              )}
            </span>
          </label>
        </div>
        {draft.solve_strategy === 'rolling' && (
          <div className="mt-2 pl-5 space-y-2">
            <div className="flex items-center gap-2">
              <label className="text-[11px] text-muted w-20">Horizon</label>
              <input
                type="number"
                min={1}
                step={1}
                value={draft.rolling_horizon ?? 168}
                onChange={e => patch({ rolling_horizon: Math.max(1, parseInt(e.target.value || '168', 10) || 168) })}
                className="bg-bg border border-border rounded px-2 py-1 text-xs font-mono text-text w-24 focus:outline-none focus:border-accent"
              />
              <span className="text-[10px] text-muted">{ROLLING_WORDS.horizon}</span>
            </div>
            <div className="flex items-center gap-2">
              <label className="text-[11px] text-muted w-20">Overlap</label>
              <input
                type="number"
                min={0}
                step={1}
                value={draft.rolling_overlap ?? 24}
                onChange={e => patch({ rolling_overlap: Math.max(0, parseInt(e.target.value || '24', 10) || 0) })}
                className="bg-bg border border-border rounded px-2 py-1 text-xs font-mono text-text w-24 focus:outline-none focus:border-accent"
              />
              <span className="text-[10px] text-muted">{ROLLING_WORDS.overlap}</span>
            </div>
            {/* Surface the SCLOPF / AC PF incompatibility BEFORE the user
                clicks Run. The backend will also reject these — this is a
                UX courtesy so they don't have to read the failure log. */}
            {(n1On || loadFlowOn) && (
              <p className="text-[10px] text-warn bg-warn/10 border border-warn/30 rounded px-2 py-1">
                Rolling horizon is not compatible with{' '}
                {n1On && 'N-1 security (What the Run computes › N-1 security)'}
                {n1On && loadFlowOn && ' or '}
                {loadFlowOn && 'Load flow (What the Run computes › Load flow)'}
                . Switch one off to run.
              </p>
            )}
            <p className="text-[10px] text-muted">
              Recommended when the full LP would exceed memory or take impractical wall time.
              Each window solves independently; <code>overlap</code> ≥ 24 helps storage SoC
              continuity in hourly models.{' '}
              <span className="text-warn">Note: the reported objective reflects only the last
              window — per-window costs are not summed by PyPSA. Use the LoadFlow / Costs
              tabs for accurate totals across the full horizon.</span>
            </p>
          </div>
        )}
        {draft.solve_strategy === 'myopic' && (
          <div className="mt-2 pl-5 space-y-2">
            <p className="text-[10px] text-muted leading-relaxed">
              Solves each investment period sequentially at full hourly detail.
              Capacities decided in one period are frozen
              (<code>extendable=False</code>, <code>capacity = optimised capacity</code>)
              before the next period is optimised, so each period sees the
              earlier ones as fixed existing capacity. Matches the way real
              planners commit to investments — pure myopic has no forward
              visibility across periods.
            </p>
            <p className="text-[10px] text-warn leading-relaxed">
              An asset can only be sized <em>once</em> unless you give it
              per-period vintage bounds (Properties panel → per-period bounds).
              Without them, the first period freezes the whole fleet and no
              later period can add capacity — if demand grows, the shortfall
              shows up as unserved energy and the run still reports optimal.
              Set bounds on every asset you expect to expand more than once.
            </p>
            <label className="flex items-center gap-2 cursor-pointer pt-1">
              <input
                type="checkbox"
                checked={draft.lf_aggregate_future ?? false}
                onChange={e => patch({ lf_aggregate_future: e.target.checked })}
                className="accent-accent"
              />
              <span className="text-xs text-text">Limited foresight: see aggregated future periods</span>
            </label>
            {draft.lf_aggregate_future && (
              <div className="ml-5 space-y-2 border-l border-border pl-3">
                <p className="text-[10px] text-muted leading-relaxed">
                  Each iteration of the myopic loop also sees representative
                  blocks for every period after the current one — clustered
                  via <code>tsam</code> on the load + renewable profiles.
                  Gives the solver forward visibility so capacity is sized
                  with future demand in mind, at a fraction of the full LP's
                  solve cost.
                </p>
                <div className="flex items-center gap-2">
                  <label className="text-[11px] text-muted w-32">Representative blocks</label>
                  <input
                    type="number"
                    min={1}
                    step={1}
                    value={draft.lf_k_periods ?? 8}
                    onChange={e => patch({ lf_k_periods: Math.max(1, parseInt(e.target.value || '8', 10) || 8) })}
                    className="bg-bg border border-border rounded px-2 py-1 text-xs font-mono text-text w-20 focus:outline-none focus:border-accent"
                  />
                  <span className="text-[10px] text-muted">per future period (≥ 8 keeps cost gap &lt; 5 %)</span>
                </div>
                <div className="flex items-center gap-2">
                  <label className="text-[11px] text-muted w-32">Block length</label>
                  <input
                    type="number"
                    min={1}
                    step={1}
                    value={draft.lf_period_length_h ?? 168}
                    onChange={e => patch({ lf_period_length_h: Math.max(1, parseInt(e.target.value || '168', 10) || 168) })}
                    className="bg-bg border border-border rounded px-2 py-1 text-xs font-mono text-text w-20 focus:outline-none focus:border-accent"
                  />
                  <span className="text-[10px] text-muted">hours (168 = weekly, 24 = daily)</span>
                </div>
                <div className="flex items-center gap-2">
                  <label className="text-[11px] text-muted w-32">Clustering</label>
                  <select
                    value={draft.lf_cluster_method ?? 'hierarchical'}
                    onChange={e => patch({ lf_cluster_method: e.target.value })}
                    className="bg-bg border border-border rounded px-2 py-1 text-xs text-text focus:outline-none focus:border-accent"
                  >
                    <option value="hierarchical">hierarchical (default)</option>
                    <option value="k_means">k-means</option>
                    <option value="k_medoids">k-medoids</option>
                  </select>
                </div>
                <label className="flex items-center gap-2 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={draft.lf_include_extreme ?? true}
                    onChange={e => patch({ lf_include_extreme: e.target.checked })}
                    className="accent-accent"
                  />
                  <span className="text-[11px] text-text">Include extreme blocks (peak-load + renewable-drought)</span>
                </label>
              </div>
            )}
            {loadFlowOn && (
              <p className="text-[10px] text-warn bg-warn/10 border border-warn/30 rounded px-2 py-1">
                Myopic foresight is not yet compatible with Load flow
                (What the Run computes › Load flow). Switch one off to run.
              </p>
            )}
            {n1On && (
              <p className="text-[10px] text-muted bg-panel border border-border rounded px-2 py-1">
                N-1 security is on — contingency constraints are applied per
                myopic iteration. Choose <code>Contingency scope</code> below
                (Horizon / Current period).
              </p>
            )}
          </div>
        )}
      </section>

      {/* ── Stage 2: post-solve AC Power Flow ──────────────── */}
      {/* Folded into the General tab (rather than its own tab) because LOPF
          is now the only run mode — AC PF is exclusively a chain after the
          LP. Lives next to Solve strategy / Validate so the user configures
          the full solve pipeline in one place. */}
      <div className="border-t border-border pt-4">
        <Stage2Panel draft={draft} patch={patch} loadFlowOn={loadFlowOn}
          onShowSwitch={() => setShowScopeRow('load_flow')} />
      </div>

      {/* ── Pre-run validation CTA ──────────────────────────────
          Detailed validation lives in the dedicated Issues panel. Surfacing
          it via a CTA here keeps the General tab focused on solve-strategy
          configuration while preserving one-click access from the place
          users land before clicking Run. */}
      <div className="border-t border-border pt-4">
        <button
          onClick={() => setSlidePanel('issues')}
          className="w-full flex items-center justify-between gap-3 px-3 py-2.5 border border-border rounded-md hover:border-accent hover:bg-accent/5 transition-colors group"
        >
          <span className="flex items-center gap-2 text-left">
            <AlertCircle size={14} className="text-accent shrink-0" />
            <span className="flex flex-col">
              <span className="text-[12px] font-medium text-text">Pre-run validation</span>
              <span className="text-[10.5px] text-muted">
                Errors block <code>Run</code>; warnings only inform. Open the Issues panel to view findings and jump to offending components.
              </span>
            </span>
          </span>
          <ArrowRight size={14} className="text-muted group-hover:text-accent shrink-0" />
        </button>
      </div>
      </>}

      {tab === 'solver' && <>
      {/* ── Solver selection ─────────────────────────────────── */}
      <section>
        <h3 className="text-h3 font-semibold text-text tracking-[-0.005em] mb-2.5">Solver</h3>
        <select
          value={draft.solver_name}
          onChange={e => patch({ solver_name: e.target.value })}
          className="w-full px-2 py-1.5 border border-border rounded text-xs bg-bg"
        >
          {(['highs', 'gurobi', 'glpk', 'cplex', 'scip', 'cbc'] as Solver[]).map(s => {
            const available = solvers?.[s] ?? false
            return (
              <option key={s} value={s} disabled={!available}>
                {s.toUpperCase()}{!available ? ' — not installed' : ''}
              </option>
            )
          })}
        </select>
        <p className="text-[11px] text-muted mt-1">
          HiGHS ships with the pixi env. Gurobi requires a license; GLPK/CBC are bundled.
        </p>
      </section>

      {/* ── Common solver options ────────────────────────────── */}
      <section>
        <h3 className="text-h3 font-semibold text-text tracking-[-0.005em] mb-2.5">{solver.toUpperCase()} options — common</h3>
        <div className="grid grid-cols-1 gap-2">
          {commonSpec.map(spec => {
            const v = opts[spec.key]
            const display = v === undefined || v === null ? '' : String(v)
            return (
              <div key={spec.key} className="flex flex-col gap-0.5">
                <label className="text-[11px] text-muted">
                  {spec.label}
                  <span className="ml-1 font-mono text-[10px] text-muted/70">({spec.key})</span>
                </label>
                {spec.kind === 'select' ? (
                  <select
                    value={display}
                    onChange={e => setOption(spec.key, coerceValue(e.target.value, spec.kind))}
                    className="px-2 py-1 border border-border rounded text-xs bg-bg"
                  >
                    <option value="">— default —</option>
                    {spec.options?.map(o => <option key={o} value={o}>{o}</option>)}
                  </select>
                ) : (
                  <input
                    type={spec.kind === 'number' ? 'number' : 'text'}
                    step={spec.step} min={spec.min}
                    value={display}
                    onChange={e => setOption(spec.key, coerceValue(e.target.value, spec.kind))}
                    placeholder="default"
                    className="px-2 py-1 border border-border rounded text-xs bg-bg"
                  />
                )}
                {spec.hint && <span className="text-[10px] text-muted">{spec.hint}</span>}
              </div>
            )
          })}
        </div>
      </section>

      {/* ── Presolve toggle ──────────────────────────────────── */}
      {/* Solver-presolve eliminates redundant rows/cols before simplex, typically
          cutting solve time 2-10×. The backend maps this single boolean to the
          right solver-specific key (HiGHS: presolve, Gurobi: Presolve, …).
          Turn off only when debugging infeasibility — presolve frequently
          rewrites the culprit row before the solver can report it. */}
      <section>
        <h3 className="text-h3 font-semibold text-text tracking-[-0.005em] mb-2.5">Presolve</h3>
        <label className="flex items-center gap-2 cursor-pointer">
          <input
            type="checkbox"
            checked={draft.presolve_enabled !== false}
            onChange={e => patch({ presolve_enabled: e.target.checked })}
            className="accent-accent"
          />
          <span className="text-xs text-text">Enable presolve (recommended)</span>
        </label>
        <p className="text-[10px] text-muted mt-1">
          Disable only when investigating infeasibility — presolve often eliminates
          the row that triggered the failure before the solver can report it.
          HiGHS always leaves it off where decisions are whole numbers (on/off units,
          modules), because it can report a wrong optimum there.
        </p>
      </section>

      {/* ── Objective scaling ────────────────────────────────── */}
      {/* Numerical-conditioning multiplier applied to the LP objective.
          Doesn't change the optimum (LP-theory invariant) — only affects
          how the solver internally sees the problem. Helpful when CAPEX (€M)
          and marginal_cost (€/MWh) span many orders of magnitude and HiGHS /
          Gurobi report conditioning warnings.

          Quick-pick buttons are listed in increasing magnitude reduction
          (closer to 1.0 = less aggressive). The slider/input below is the
          authoritative control — covers values the buttons don't. */}
      <section>
        <h3 className="text-h3 font-semibold text-text tracking-[-0.005em] mb-2.5">
          Objective scaling
          <span className="ml-2 font-mono text-[10px] font-normal text-muted">(user_objective_scale)</span>
        </h3>
        <p className="text-[11px] text-muted mb-2 leading-relaxed">
          Multiplies the LP objective by a positive constant for solver
          numerical conditioning. The optimal solution <em>doesn't change</em>
          {' '}(an LP invariant) — only the solver's internal magnitudes shift.
          Reported <code>n.objective</code> and LP duals are divided back
          by this factor post-solve so user-facing € stays unchanged.
        </p>
        {/* Auto-scale toggle — lets the solver pick the scale itself from the
            cost-coefficient spread. Overrides the manual value below; a no-op
            for well-conditioned models. */}
        <label className="flex items-start gap-2 mb-2.5 p-2 rounded border border-border bg-bg-2 cursor-pointer">
          <input
            type="checkbox"
            checked={!!draft.auto_objective_scale}
            onChange={e => patch({ auto_objective_scale: e.target.checked })}
            className="mt-0.5"
          />
          <span className="text-[11px] leading-relaxed">
            <span className="font-medium text-text">Auto-scale objective</span>
            <span className="text-muted">
              {' '}— let the solver choose the scale (a power of 10) from the model's
              cost-coefficient spread. Engages only for ill-conditioned models and
              overrides the manual value below. The pre-solve{' '}
              <code className="text-accent">[NUMERICS]</code> log line reports the
              chosen factor.
            </span>
          </span>
        </label>
        {solver === 'highs' && (
          <p className="text-[10.5px] text-muted mb-2 leading-relaxed bg-bg-2 border border-border rounded px-2 py-1.5">
            <span className="font-medium text-text">Two same-named options exist.</span>
            {' '}This GUI field (a <em>float multiplier</em>) acts at the linopy layer
            before HiGHS sees the problem. The native HiGHS{' '}
            <code className="text-accent">user_objective_scale</code> option in the
            common params below is a <em>base-10 exponent integer</em> applied by HiGHS
            internally. Use whichever fits — they do the same job. Don't set both,
            since the effects compound.
          </p>
        )}
        {/* Manual controls — dimmed + disabled while Auto-scale is on, since
            auto overrides them. */}
        <div className={draft.auto_objective_scale ? 'opacity-40 pointer-events-none select-none' : ''}>
          <div className="flex flex-wrap items-center gap-2 mb-1.5">
            {[
              { value: 1e-6, label: '×10⁻⁶' },
              { value: 1e-3, label: '×10⁻³' },
              { value: 1,    label: '×1 (default)' },
              { value: 1e3,  label: '×10³' },
              { value: 1e6,  label: '×10⁶' },
            ].map(opt => {
              const active = Math.abs((draft.user_objective_scale ?? 1) - opt.value) < 1e-12
              return (
                <button
                  key={opt.value}
                  disabled={!!draft.auto_objective_scale}
                  onClick={() => patch({ user_objective_scale: opt.value })}
                  className={`px-2 py-1 rounded text-[11px] border transition-colors ${
                    active
                      ? 'border-accent bg-accent/10 text-accent font-medium'
                      : 'border-border text-muted hover:text-text hover:border-text/30'
                  }`}
                >
                  {opt.label}
                </button>
              )
            })}
          </div>
          <div className="flex items-center gap-2 mt-2">
            <label className="text-[11px] text-muted">Custom</label>
            <input
              type="number"
              step="any"
              min={0}
              disabled={!!draft.auto_objective_scale}
              value={draft.user_objective_scale ?? 1}
              onChange={e => {
                const v = parseFloat(e.target.value)
                patch({ user_objective_scale: Number.isFinite(v) && v > 0 ? v : 1 })
              }}
              className="px-2 py-1 border border-border rounded text-xs bg-bg font-mono w-32"
            />
            {!draft.auto_objective_scale && (draft.user_objective_scale ?? 1) !== 1 && (
              <span className="text-[10px] text-warn font-mono">
                non-identity scaling active
              </span>
            )}
          </div>
        </div>
        <details className="mt-2 text-[10.5px] text-muted">
          <summary className="cursor-pointer hover:text-text">When to use this</summary>
          <ul className="list-disc pl-5 mt-1.5 space-y-1 leading-relaxed">
            <li>
              <span className="font-medium text-text">Solver reports "objective range too large"</span>
              {' '}or "numerical-conditioning" warnings — try a scale of <code>1e-3</code> or
              <code> 1e-6</code> to convert € → k€ → M€.
            </li>
            <li>
              <span className="font-medium text-text">Tiny LPs with sub-€/MWh costs</span>
              {' '}— a scale of <code>1e3</code> can recover bits the solver would otherwise lose.
            </li>
            <li>
              <span className="font-medium text-text">Default (1.0)</span> is correct for almost every
              practical case. Touch this only if HiGHS / Gurobi explicitly complain.
            </li>
            <li>
              Invalid values (non-positive, non-finite) silently fall back to 1.0 — see the
              <code> [OBJ-SCALE]</code> log line during the next solve to confirm what scale was applied.
            </li>
          </ul>
        </details>
      </section>

      {/* ── Advanced free-form ───────────────────────────────── */}
      <section>
        <div className="flex items-center justify-between mb-2">
          <h3 className="text-h3 font-semibold text-text tracking-[-0.005em]">Advanced — raw solver_options</h3>
          <button
            type="button"
            onClick={() => setOption(`option_${advancedEntries.length + 1}`, '')}
            className="flex items-center gap-1 text-[11px] text-muted hover:text-accent"
          ><Plus size={11} /> Add</button>
        </div>
        <p className="text-[10px] text-muted mb-2">
          Anything here is passed verbatim to the solver. Useful for niche tuning that isn't
          in the common form.
        </p>
        <div className="flex flex-col gap-1">
          {advancedEntries.length === 0 && (
            <div className="text-[11px] text-muted italic">No extra options.</div>
          )}
          {advancedEntries.map(([k, v], idx) => (
            <div key={`${idx}-${k}`} className="flex gap-1">
              <input
                type="text" value={k}
                onChange={e => renameAdvancedKey(k, e.target.value)}
                placeholder="key"
                className="flex-1 px-2 py-1 border border-border rounded text-xs bg-bg font-mono"
              />
              <input
                type="text" value={v === null || v === undefined ? '' : String(v)}
                onChange={e => setOption(k, coerceValue(e.target.value, 'string'))}
                placeholder="value"
                className="flex-1 px-2 py-1 border border-border rounded text-xs bg-bg font-mono"
              />
              <button
                type="button" onClick={() => setOption(k, null)}
                className="px-1 text-muted hover:text-danger"
                title="Remove"
              ><Trash2 size={12} /></button>
            </div>
          ))}
        </div>
      </section>
      </>}

      {tab === 'dispatch' && <>
      {/* ── Unit Commitment (MIP) ────────────────────────────── */}
      {/* Active only when at least one generator has committable=True. With
          UC the LP becomes a MILP and these knobs control how hard the
          solver works to close the gap between the best integer solution
          and the LP relaxation lower bound. */}
      <UnitCommitment draft={draft} patch={patch} />

      {/* ── Economic assumptions ─────────────────────────────── */}
      {/* Discount rate, default lifetime, CO2 price. Applied transiently at
          solve time and reverted after the solve — the network on disk
          stays unchanged. */}
      <EconomicAssumptions draft={draft} patch={patch} />

      {/* ── Operating reserve (homer-parity 01b; control-strategy 03) ── */}
      <OperatingReserveBlock draft={draft} patch={patch} onError={setReserveError} />
      </>}

      {tab === 'network' && <>
      {/* ── Transmission losses ──────────────────────────────── */}
      <section>
        <h3 className="text-h3 font-semibold text-text tracking-[-0.005em] mb-2.5">Transmission losses</h3>
        {/* Losses are ignored when SCLOPF is on — PyPSA's
            optimize_security_constrained doesn't accept the kwarg and the
            LODF formulation assumes a lossless DC network. Grey out so the
            user doesn't expect a no-op to take effect. */}
        <label className={`flex items-center justify-between p-2 border border-border rounded ${n1On ? 'opacity-50 cursor-not-allowed' : ''}`}>
          <span className="text-xs">
            Enable transmission losses
            <span className="block text-[11px] text-muted">
              {n1On
                ? 'Disabled — N-1 security cannot model losses (it assumes a lossless DC network).'
                : 'Iterative solve that approximates AC line losses.'}
            </span>
          </span>
          <input
            type="checkbox" checked={draft.transmission_losses && !n1On}
            disabled={n1On}
            onChange={e => patch({ transmission_losses: e.target.checked })}
          />
        </label>
      </section>

      {/* ── Value of Lost Load (VOLL) ────────────────────────── */}
      <ReliabilityAssumptions draft={draft} patch={patch} goal={goal} goalEdits={goalEdits} co2Limit={shared.co2 ? cfg?.co2_limit_t_per_yr ?? null : undefined}
        studyBasis={studyChain ? <StudyBasisTable /> : undefined}
        unsaved={improveFill && !improveFill.saved ? { voll: improveFill.voll, goal: improveFill.goal } : undefined}
        onGoalEdits={e => {
          setGoalEdits(e)
          const { patch: p, error } = goalPatchFromEdits(e)
          if (!error) patch(p)
        }}>
        <ScucSettings draft={draft} patch={patch} onError={setScucError} />
        <ContingencySettings draft={draft} patch={patch} onError={setContingencyError} />
      </ReliabilityAssumptions>

      {/* ── Off-grid constraints (homer-parity 01a; 01b joins it) ── */}
      <OffGridConstraints draft={draft} patch={patch} onError={setOffGridError} />

      {/* ── Stress scenarios (the registry the B/C sweep reads) ─── */}
      <StressConditionsSection project={currentProject} />

      {/* ── N-1 Security-Constrained LOPF ────────────────────── */}
      <SclopfPanel draft={draft} patch={patch} n1On={n1On} onShowSwitch={() => setShowScopeRow('n1_sclopf')} />
      </>}

      {tab === 'design_goal' && hasDesignGoal && <IntegratedGoalCard />}

      {tab === 'constraints' && <>
      {/* ── Global constraints ───────────────────────────────── */}
      <GlobalConstraints />
      </>}
      </div>

      {/* ── Save ─────────────────────────────────────────────── */}
      {/* Outside the tab body so it's always reachable. Pinned to the
          bottom edge of the panel with a top border for separation. */}
      {improveFill && !improveFill.saved && (
        <p role="status" data-testid="solver-improve-unsaved" className="px-3 pt-2 text-[11px] text-warn">
          {improveFillText(improveFill)}
        </p>
      )}
      {improveFill?.saved && (
        <p role="status" data-testid="solver-improve-saved" className="px-3 pt-2 text-[11px] text-muted">
          Goal saved for every study. Run the study again to see its effect:{' '}
          <button type="button" data-testid="solver-improve-run-study" onClick={() => showResultsTab('adequacy')}
            className="text-link underline underline-offset-2 hover:text-accent">Results › Adequacy</button>
        </p>
      )}
      {/* The goal of the integrated design has its own "Save goal". */}
      {tab !== 'design_goal' && <div className="flex gap-2 p-3 border-t border-border bg-bg">
        <button
          onClick={() => draft && save.mutate(draft)}
          disabled={save.isPending || saveBlock !== null}
          title={saveBlock ?? undefined}
          className="flex-1 px-3 py-1.5 bg-accent text-white rounded text-xs font-medium hover:bg-accent/90 disabled:opacity-40"
        >{save.isPending ? 'Saving…' : 'Save settings'}</button>
        <button
          onClick={() => {
            if (!cfg) return
            // Reset BOTH the draft and the baseline to the live cfg.
            // Without resetting baselineRef, a subsequent Save would
            // diff the freshly-cfg-derived draft against the stale
            // baseline — re-PUTting any field that drifted since the
            // initial hydration (i.e. sibling-page edits) and
            // re-introducing exactly the stale-draft bug this whole
            // mutation flow was rewritten to avoid.
            setDraft(cfg)
            baselineRef.current = JSON.parse(JSON.stringify(cfg))
            setGoalEdits({})
            setImproveFill(null)
          }}
          className="px-3 py-1.5 border border-border rounded text-xs text-muted hover:text-text"
        >Revert</button>
      </div>}
    </div>
  )
}

// ── Global constraints sub-section ──────────────────────────────────────────
// Network-wide policy constraints stored in `n.global_constraints`. The form
// (add, and edit in place) is rendered from the asset schema's descriptors
// (M5b, pages/solver/GlobalConstraintForm.tsx); each of PyPSA's five types
// shows only the fields it reads.
//
// "CO2 cap preset" is the most common entry point: it fills the add form with
// carrier_attribute='co2_emissions' and sense='<='.

type GlobalConstraint = GlobalConstraintRow

export function GlobalConstraints() {
  const qc = useQueryClient()
  const currentProject = useUIStore(s => s.currentProject)
  const { data: rawRows = [] } = useQuery({
    queryKey: ['global_constraints'],
    queryFn: networkApi.getGlobalConstraints,
  })
  const rows = rawRows as unknown as GlobalConstraint[]
  // Investment periods drive the "Period" dropdown — empty list ⇒ flat
  // network, where the dropdown collapses to "Horizon-wide" only.
  const { data: invPeriods } = useQuery({
    queryKey: nk(currentProject, 'investmentPeriods'),
    queryFn: networkApi.getInvestmentPeriods,
  })
  const periods = useMemo<number[]>(() => {
    const arr = (invPeriods?.periods ?? []) as number[]
    return [...arr].sort((a, b) => a - b)
  }, [invPeriods])

  // The add form's starting row; a new key remounts it (the CO2 preset, Cancel).
  const [addSeed, setAddSeed] = useState<{ row: GlobalConstraint; key: number }>({ row: NEW_CONSTRAINT, key: 0 })
  const [editing, setEditing] = useState<string | null>(null)
  const editRow = rows.find(r => r.name === editing) ?? null

  const deleteMut = useMutation({
    mutationFn: (name: string) => networkApi.deleteGlobalConstraint(name),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['global_constraints'] })
      toast.success('Constraint removed')
    },
    onError: () => toast.error('Failed to remove constraint'),
  })

  const presetCO2 = () => setAddSeed(s => ({
    key: s.key + 1,
    row: { ...NEW_CONSTRAINT, name: 'co2_cap', constant: 100_000_000 },
  }))

  return (
    <section className="border-t border-border pt-4">
      <div className="flex items-center justify-between mb-2">
        <h3 className="text-h3 font-semibold text-text tracking-[-0.005em]">Global constraints</h3>
        <button
          onClick={presetCO2}
          className="flex items-center gap-1 text-[11px] text-muted hover:text-success"
          title="Quick-add a CO2 emissions cap"
        ><Leaf size={11} /> CO2 cap preset</button>
      </div>
      <p className="text-[11px] text-muted mb-2">
        Network-wide policy constraints applied during the LOPF solve. Stored in
        <code className="mx-1">n.global_constraints</code>.
      </p>

      {/* Existing constraints */}
      {rows.length > 0 && (
        <div className="border border-border rounded mb-3 overflow-hidden">
          <table className="w-full text-xs">
            <thead className="bg-panel">
              <tr className="border-b border-border">
                <th className="text-left  px-2 py-1.5 text-[10px] font-semibold text-muted uppercase">Name</th>
                <th className="text-left  px-2 py-1.5 text-[10px] font-semibold text-muted uppercase">Type</th>
                <th className="text-left  px-2 py-1.5 text-[10px] font-semibold text-muted uppercase">Carrier</th>
                <th className="text-left  px-2 py-1.5 text-[10px] font-semibold text-muted uppercase" title="Empty = horizon-wide (sums across every period). A year value = applies only within that investment period.">Period</th>
                <th className="text-left  px-2 py-1.5 text-[10px] font-semibold text-muted uppercase">Sense</th>
                <th className="text-right px-2 py-1.5 text-[10px] font-semibold text-muted uppercase">Constant</th>
                <th className="px-2 py-1.5"></th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => {
                const periodVal = r.investment_period
                // PyPSA stores the no-period sentinel as NaN OR -1 depending
                // on version. Treat anything outside a reasonable year range
                // (1900-2200) as horizon-wide.
                const isHorizon = periodVal == null
                  || !Number.isFinite(periodVal as number)
                  || (periodVal as number) < 1900 || (periodVal as number) > 2200
                return (
                  <tr key={r.name} className="border-b border-border/40">
                    <td className="px-2 py-1 font-mono text-[11px]">{r.name}</td>
                    <td className="px-2 py-1 text-[11px] text-muted">{r.type}</td>
                    <td className="px-2 py-1 text-[11px]">
                      {r.carrier_attribute || r.carrier || '—'}
                    </td>
                    <td className="px-2 py-1 text-[11px]">
                      {isHorizon
                        ? <span className="text-muted italic">horizon</span>
                        : <span className="font-mono text-accent">{periodVal}</span>}
                    </td>
                    <td className="px-2 py-1 text-[11px] font-mono">{r.sense}</td>
                    <td className="px-2 py-1 text-[11px] font-mono text-right">{Number(r.constant).toLocaleString()}</td>
                    <td className="px-2 py-1 text-right whitespace-nowrap">
                      <button onClick={() => setEditing(r.name)} aria-label={`Edit constraint ${r.name}`}
                        className="text-muted hover:text-accent mr-1.5" title="Edit">
                        <Pencil size={11} />
                      </button>
                      <button onClick={() => deleteMut.mutate(r.name)}
                        className="text-muted hover:text-danger" title="Delete">
                        <Trash2 size={11} />
                      </button>
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      )}

      {editRow ? (
        <GlobalConstraintForm key={`edit-${editRow.name}`} editing={editRow.name} seed={editRow} periods={periods}
          onDone={() => setEditing(null)} />
      ) : (
        <GlobalConstraintForm key={`add-${addSeed.key}`} editing={null} seed={addSeed.row} periods={periods}
          onDone={() => setAddSeed(s => ({ ...s, key: s.key + 1 }))} />
      )}

      {/* Fuel-limit-per-period shortcut. Translates a (carrier, period, MWh)
          triple into one `operational_limit` global constraint per row —
          saves clicking through the generic form for every (carrier, period)
          combination. */}
      <FuelLimitsPerPeriod existingRows={rows} />
    </section>
  )
}

// ── Fuel-limit-per-period shortcut ────────────────────────────────────────
// A matrix-style editor that surfaces every (carrier, period) cell and lets
// the user type a MWh cap. Saves one `operational_limit` global constraint
// per non-empty cell. Reads back the same set on every render so the table
// always reflects what's actually applied to the LP.
function FuelLimitsPerPeriod({ existingRows }: { existingRows: GlobalConstraint[] }) {
  const qc = useQueryClient()
  const currentProject = useUIStore(s => s.currentProject)
  const { data: carriers = [] } = useQuery({
    queryKey: nk(currentProject, 'carriers'),
    queryFn: networkApi.getCarriers,
  })
  const { data: invPeriods } = useQuery({
    queryKey: nk(currentProject, 'investmentPeriods'),
    queryFn: networkApi.getInvestmentPeriods,
  })

  // Derive the period list. Empty for single-period (flat) networks —
  // we still show a "horizon-wide" pseudo-period so users can cap
  // annual fuel use without enabling multi-period.
  type PeriodKey = number | 'horizon'
  const periods = useMemo<PeriodKey[]>(() => {
    const arr = (invPeriods?.periods ?? []) as number[]
    if (!arr || arr.length === 0) return ['horizon']
    return [...arr].sort((a, b) => a - b)
  }, [invPeriods])

  // Build a fast lookup of (carrier|period) → existing constraint row, so
  // when the user types a number into a cell we know whether to update an
  // existing constraint or POST a new one. Naming convention:
  //     fuel_limit_<carrier>_<period>
  // Pre-existing operational_limit rows the user created via the generic
  // form are matched by carrier+period regardless of name.
  type CellKey = string
  const cellKey = (carrier: string, period: PeriodKey) =>
    `${carrier}|${period}`
  const byCell = useMemo(() => {
    const map = new Map<CellKey, GlobalConstraint>()
    for (const r of existingRows) {
      if (r.type !== 'operational_limit') continue
      const p: PeriodKey = r.investment_period != null
        ? Number(r.investment_period) : 'horizon'
      if (r.carrier) map.set(cellKey(r.carrier, p), r)
    }
    return map
  }, [existingRows])

  // Local edit buffer — keyed by cellKey, value is the typed string.
  const [drafts, setDrafts] = useState<Record<CellKey, string>>({})

  const upsertMut = useMutation({
    mutationFn: async ({ carrier, period, mwh }: { carrier: string; period: PeriodKey; mwh: number | null }) => {
      const key = cellKey(carrier, period)
      const existing = byCell.get(key)
      const name = existing?.name ?? `fuel_limit_${carrier}_${period}`
      if (mwh == null) {
        // Empty cell ⇒ delete the constraint if one exists.
        if (existing) await networkApi.deleteGlobalConstraint(existing.name)
        return
      }
      const body = {
        name,
        type: 'operational_limit',
        sense: '<=',
        constant: mwh,
        carrier,
        investment_period: period === 'horizon' ? undefined : (period as number),
      }
      if (existing) await networkApi.updateGlobalConstraint(existing.name, body)
      else          await networkApi.createGlobalConstraint(body)
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['global_constraints'] })
    },
    onError: (e: { response?: { data?: { detail?: string } } }) =>
      toast.error(e.response?.data?.detail ?? 'Failed to save fuel limit'),
  })

  const onBlur = (carrier: string, period: PeriodKey) => {
    const k = cellKey(carrier, period)
    const raw = drafts[k]
    if (raw === undefined) return  // user didn't touch this cell
    const trimmed = raw.trim()
    let mwh: number | null
    if (trimmed === '') mwh = null
    else {
      const v = Number(trimmed)
      if (!Number.isFinite(v) || v < 0) { toast.error('Must be a non-negative number'); return }
      mwh = v
    }
    upsertMut.mutate({ carrier, period, mwh })
    setDrafts(d => { const c = { ...d }; delete c[k]; return c })
  }

  // Hide carriers that wouldn't normally have a fuel limit — buses' own
  // carrier (AC/DC), purely electrical labels, etc. Keep the
  // "could-be-fuel" carriers visible: anything that has co2_emissions > 0,
  // OR is in the typical fuel-fossil keyword list.
  const FUEL_KEYWORDS = ['coal', 'lignite', 'gas', 'ocgt', 'ccgt', 'oil',
                          'biomass', 'biogas', 'nuclear', 'uranium',
                          'h2', 'hydrogen']
  const fuelCarriers = useMemo(() => {
    return (carriers as Array<{ name: string; co2_emissions?: number }>)
      .filter(c => {
        const n = (c.name ?? '').toLowerCase()
        if (c.co2_emissions && c.co2_emissions > 0) return true
        return FUEL_KEYWORDS.some(k => n.includes(k))
      })
      .map(c => c.name)
      .sort()
  }, [carriers])

  if (fuelCarriers.length === 0) {
    return (
      <div className="mt-3 border-t border-border pt-3">
        <div className="text-[10px] text-muted uppercase tracking-wide mb-1.5">
          Fuel limits per period
        </div>
        <p className="text-[11px] text-muted">
          No fuel-bearing carriers detected. Add carriers with{' '}
          a CO₂ emissions factor above zero (or named like
          <code> coal / gas / oil / biomass / nuclear / h2</code>) to use
          this shortcut. Visit the <span className="font-medium text-text">Carriers</span> tab
          (bottom panel) to set CO₂ intensities.
        </p>
      </div>
    )
  }

  return (
    <div className="mt-3 border-t border-border pt-3">
      <div className="flex items-center justify-between mb-1.5">
        <div className="text-[10px] text-muted uppercase tracking-wide">
          Fuel limits per period
          <span className="ml-2 lowercase normal-case text-muted/80">
            (operational_limit, MWh)
          </span>
        </div>
        <span className="text-[10px] text-muted">
          {periods[0] === 'horizon' ? 'Horizon-wide' : `${periods.length} period(s)`}
        </span>
      </div>
      <p className="text-[11px] text-muted mb-2 leading-relaxed">
        Cap the total dispatch (MWh) of each fuel-bearing carrier per
        investment period. Blank cell = no cap. Each non-empty cell is
        saved as one <code>operational_limit</code> global constraint
        named <code>fuel_limit_&lt;fuel&gt;_&lt;period&gt;</code>.
      </p>
      <div className="border border-border rounded overflow-auto max-h-72">
        <table className="w-full text-xs">
          <thead className="sticky top-0 bg-panel z-10">
            <tr className="border-b border-border">
              <th className="text-left px-2 py-1.5 text-[10px] font-semibold text-muted uppercase">Carrier</th>
              {periods.map(p => (
                <th key={String(p)} className="text-right px-2 py-1.5 text-[10px] font-semibold text-muted uppercase whitespace-nowrap">
                  {p === 'horizon' ? 'Horizon' : p}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {fuelCarriers.map(carrier => (
              <tr key={carrier} className="border-b border-border/40">
                <td className="px-2 py-1 font-mono text-[11px]">{carrier}</td>
                {periods.map(p => {
                  const k = cellKey(carrier, p)
                  const existing = byCell.get(k)
                  const displayValue = drafts[k] !== undefined
                    ? drafts[k]
                    : (existing?.constant != null ? String(existing.constant) : '')
                  return (
                    <td key={String(p)} className="px-1 py-0.5 text-right">
                      <input
                        // `key` includes the existing value so React remounts
                        // when the cached constant changes — without this,
                        // the uncontrolled `defaultValue` would never refresh
                        // after a successful save (documented footgun).
                        key={`${k}-${existing?.constant ?? ''}`}
                        type="number"
                        step="any"
                        min={0}
                        value={displayValue}
                        onChange={e => setDrafts(d => ({ ...d, [k]: e.target.value }))}
                        onBlur={() => onBlur(carrier, p)}
                        onKeyDown={e => {
                          if (e.key === 'Enter') (e.target as HTMLInputElement).blur()
                          if (e.key === 'Escape') {
                            setDrafts(d => { const c = { ...d }; delete c[k]; return c })
                            ;(e.target as HTMLInputElement).blur()
                          }
                        }}
                        placeholder="—"
                        className="w-full px-1.5 py-0.5 border border-transparent rounded text-[11px] font-mono text-right bg-transparent focus:bg-bg focus:border-accent hover:border-border"
                      />
                    </td>
                  )
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="text-[10px] text-muted mt-1.5">
        Blank cell ⇒ no cap (deletes the underlying constraint).
        Tip: hit <kbd className="px-1 border border-border rounded text-[9px] font-mono">Enter</kbd>
        {' '}to save, <kbd className="px-1 border border-border rounded text-[9px] font-mono">Esc</kbd>
        {' '}to revert an in-progress edit.
      </p>
    </div>
  )
}

// ─────────────────────────────────────────────────────────────────────────────
// Modelling Assumptions section — two sub-cards driving the transient
// solve-time knobs (discount rate / lifetime / CO2 price / VOLL). Lives
// between the Advanced solver options and the Global Constraints section so
// the user reads: "how to solve → what modelling assumptions → what
// constraints" top-to-bottom. Multi-period planning (toggle + years +
// per-period weightings) lives under Model Horizon.
// ─────────────────────────────────────────────────────────────────────────────

// EconomicAssumptions lives under the Dispatch tab. Three transient-at-solve
// fields (discount rate, default lifetime, CO2 price) that the backend applies
// before n.optimize() and reverts after — the network on disk stays unchanged.
/** A rate set under Economics (section 7): shown here, edited there. */
function ReadOnlyRate({ label, value }: { label: string; value: number | null | undefined }) {
  return (
    <div className="flex flex-col gap-1" data-testid={`solver-rate-${label.split(' ')[0].toLowerCase()}`}>
      <span className="text-[10px] text-muted">{label} (%)</span>
      <span className="text-xs font-mono text-text py-0.5">
        {value == null || Number.isNaN(value) ? 'not set' : Number((value * 100).toFixed(4))}
      </span>
      <button type="button" className="text-[10px] underline text-left" onClick={() => openSectionInExpert('commercial')}>
        Edit in Commercial &amp; parties
      </button>
    </div>
  )
}

export function EconomicAssumptions({
  draft, patch,
}: {
  draft: SolverConfig
  patch: (p: Partial<SolverConfig>) => void
}) {
  return (
    <section id="solver-economic-assumptions" className="border border-border rounded">
      <div className="px-3 py-1.5 border-b border-border bg-panel text-[10px] font-semibold uppercase tracking-wide text-muted">
        Economic assumptions
      </div>
      <div className="grid grid-cols-4 gap-3 p-3">
        <ReadOnlyRate label="Discount rate" value={draft.discount_rate} />
        <ReadOnlyRate label="Inflation rate" value={draft.inflation_rate} />
        <NumberField
          label="Default lifetime"
          unit="yr"
          // Same NaN-defence: missing `default_lifetime` on legacy
          // payloads would render the input as blank/uncontrolled.
          value={draft.default_lifetime ?? 25}
          step={1}
          onChange={v => patch({ default_lifetime: v })}
          hint="Fallback lifetime when an asset's own `lifetime` is empty or infinite. Combined with the discount rate, defines the annuity factor used to compute capital_cost from overnight_cost."
        />
        <NumberField
          label="CO₂ price (default)"
          unit="€/tCO₂"
          value={draft.co2_price ?? 0}
          step={1}
          onChange={v => patch({ co2_price: v })}
          hint="Default surcharge added to fossil generators' marginal_cost as co2_emissions × price / efficiency. Used at every snapshot UNLESS a per-period override is set below (multi-period only)."
        />
      </div>

      <div className="px-3 pb-3">
        <label className="flex items-center gap-2 cursor-pointer">
          <input
            type="checkbox"
            checked={draft.co2_price_pays_removal === true}
            onChange={e => patch({ co2_price_pays_removal: e.target.checked })}
            className="accent-accent"
          />
          <span className="text-xs text-text">Pay for removed CO₂ at this price</span>
        </label>
        <p className="text-[10px] text-muted mt-1">
          A plant that removes CO₂ (a carrier with negative CO₂ emissions, or an hourly CO₂ figure below 0) earns the CO₂ price for each tonne. Off: it earns nothing for it. Without a CO₂ price it has no effect. A period with its own price pays that price.
        </p>
      </div>

      {/* ── Per-period CO₂ price (multi-period only) ─────────────────── */}
      <Co2PricePerPeriod draft={draft} patch={patch} />

      <p className="text-[10px] text-muted px-3 pb-3">
        Applied transiently at solve time and reverted after. The network state
        on disk (and exported .nc) stays unchanged — these are LP transforms.
      </p>
    </section>
  )
}

// ── Per-period CO2 price table ────────────────────────────────────────────
// Reads investment periods from /api/network/investment_periods. Each row
// is a period; the input value is €/tCO2 for that period. Blank cell
// falls back to the scalar `co2_price` (which is shown as the placeholder).
// On single-period (flat) networks this section renders a hint pointing
// users at the scalar field above.
function Co2PricePerPeriod({
  draft, patch,
}: {
  draft: SolverConfig
  patch: (p: Partial<SolverConfig>) => void
}) {
  const currentProject = useUIStore(s => s.currentProject)
  const { data: invPeriods } = useQuery({
    queryKey: nk(currentProject, 'investmentPeriods'),
    queryFn: networkApi.getInvestmentPeriods,
  })
  const periods = useMemo<number[]>(() => {
    const arr = (invPeriods?.periods ?? []) as number[]
    return [...arr].sort((a, b) => a - b)
  }, [invPeriods])

  // Local edit buffer so we don't fire a patch on every keystroke.
  const [drafts, setDrafts] = useState<Record<string, string>>({})

  if (!draft.multi_investment_periods || periods.length === 0) {
    return (
      <div className="px-3 pb-3 text-[10px] text-muted">
        Per-period CO₂ price table appears when multi-period planning is enabled
        and at least one investment period is defined.{' '}
        {draft.multi_investment_periods
          ? <>Add periods under <span className="font-medium text-text">Model Horizon</span>.</>
          : <>Set <span className="font-medium text-text">Model Horizon → Mode</span> to Multi-period.</>}
      </div>
    )
  }

  const current = draft.co2_price_per_period ?? {}
  const onBlur = (period: number) => {
    const k = String(period)
    if (drafts[k] === undefined) return
    const raw = drafts[k].trim()
    const next = { ...current }
    if (raw === '') {
      delete next[k]
    } else {
      const v = Number(raw)
      if (!Number.isFinite(v) || v < 0) {
        toast.error('CO₂ price must be a non-negative number')
        return
      }
      next[k] = v
    }
    patch({ co2_price_per_period: next })
    setDrafts(d => { const c = { ...d }; delete c[k]; return c })
  }

  return (
    <div className="px-3 pb-3">
      <div className="flex items-center justify-between mb-1.5">
        <div className="text-[10px] text-muted uppercase tracking-wide">
          CO₂ price per investment period
          <span className="ml-2 lowercase normal-case text-muted/80">(€/tCO₂)</span>
        </div>
        <span className="text-[10px] text-muted">
          {periods.length} period(s) · default {draft.co2_price.toFixed(1)}
        </span>
      </div>
      <p className="text-[11px] text-muted mb-2 leading-relaxed">
        Override the default CO₂ price per period — e.g. 20 €/tCO₂ in 2026,
        25 €/tCO₂ in 2027. Empty cell falls back to the default above.
        Backend applies these via the time-varying{' '}
        each generator’s running-cost series at solve time, so the LP sees
        the right surcharge at every snapshot.
      </p>
      <div className="grid grid-cols-2 sm:grid-cols-4 gap-1.5">
        {periods.map(p => {
          const key = String(p)
          const draftVal = drafts[key]
          const persisted = current[key]
          const displayValue = draftVal !== undefined
            ? draftVal
            : (persisted != null ? String(persisted) : '')
          return (
            <label key={p}
                   className="flex flex-col gap-0.5 border border-border rounded px-2 py-1 bg-bg">
              <span className="text-[10px] text-muted font-mono">{p}</span>
              <input
                // Force remount when persisted value changes so the field
                // re-syncs after a save (uncontrolled-input footgun).
                key={`${p}-${persisted ?? ''}`}
                type="number"
                step="any"
                min={0}
                value={displayValue}
                onChange={e => setDrafts(d => ({ ...d, [key]: e.target.value }))}
                onBlur={() => onBlur(p)}
                onKeyDown={e => {
                  if (e.key === 'Enter') (e.target as HTMLInputElement).blur()
                  if (e.key === 'Escape') {
                    setDrafts(d => { const c = { ...d }; delete c[key]; return c })
                    ;(e.target as HTMLInputElement).blur()
                  }
                }}
                placeholder={draft.co2_price ? draft.co2_price.toFixed(1) : '0'}
                className="px-1.5 py-0.5 border border-transparent rounded text-[11px] font-mono bg-bg
                           focus:border-accent hover:border-border"
              />
            </label>
          )
        })}
      </div>
    </div>
  )
}

/** The goal as the draft holds it, for a mount without the goal query: a set
 *  value is stored, an unset one the default. */
function goalFromDraft(d: SolverConfig): ReliabilityGoal {
  const pick = <T,>(v: T | null | undefined, dflt: T) =>
    (v != null ? { value: v, source: 'stored' as const } : { value: dflt, source: 'default' as const })
  return {
    target_lole_h: pick<number | null>(d.target_lole_h, null),
    ens_cap_permyriad: pick<number | null>(d.ens_cap_permyriad, null),
    mc_draws: pick(d.mc_draws, 500),
    site_archetype: pick(d.site_archetype, 'strong_grid' as const),
  }
}

export function UnitCommitment({ draft, patch }: { draft: SolverConfig; patch: (p: Partial<SolverConfig>) => void }) {
  const relaxedStarts = draft.process_uc === 'relaxed' || draft.process_uc === 'linearised'
  // Untouched, the gap follows the plan: the stored 0.01 is not what a plan with process units uses.
  const automaticGap = !draft.mip_gap_chosen && (draft.mip_gap ?? 0.01) === 0.01
  const automatic = { mip_gap: 0.01, mip_gap_chosen: false }
  // What is typed, until the field is left: "0" and "0." are on the way to 0.005, not a value.
  const [typedGap, setTypedGap] = useState<string | null>(null)
  return (
    <section>
      <h3 className="text-h3 font-semibold text-text tracking-[-0.005em] mb-2.5">Unit Commitment (MIP)</h3>
      <div className="space-y-2">
        <div className="flex items-center gap-2">
          <label className="text-[11px] text-muted w-28">MIP gap</label>
          <input
            type="number"
            step="0.001"
            min={0}
            max={1}
            value={typedGap ?? (automaticGap ? '' : draft.mip_gap)}
            placeholder="Automatic"
            aria-label="MIP gap"
            onChange={e => {
              setTypedGap(e.target.value)
              const typed = parseFloat(e.target.value)
              if (typed > 0) patch({ mip_gap: Math.min(1, typed), mip_gap_chosen: true })
            }}
            onBlur={() => {
              if (typedGap !== null && !(parseFloat(typedGap) > 0)) patch(automatic)
              setTypedGap(null)
            }}
            className="bg-bg border border-border rounded px-2 py-1 text-xs font-mono text-text w-24 focus:outline-none focus:border-accent"
          />
          <span className="text-[10px] text-muted">{automaticGap
            ? 'automatic: 0.01 or 0.1 % with process units, 1 % otherwise'
            : 'relative tolerance (0.01 = 1 % of optimal)'}</span>
          {!automaticGap && (
            <button type="button" onClick={() => patch(automatic)}
              className="text-[10px] text-accent hover:underline">Use automatic</button>
          )}
        </div>
        <div className="flex items-center gap-2">
          <label className="text-[11px] text-muted w-28">Time limit</label>
          <input
            type="number"
            step={60}
            min={0}
            value={draft.mip_time_limit_s ?? 0}
            onChange={e => patch({ mip_time_limit_s: Math.max(0, parseFloat(e.target.value || '0') || 0) })}
            className="bg-bg border border-border rounded px-2 py-1 text-xs font-mono text-text w-24 focus:outline-none focus:border-accent"
          />
          <span className="text-[10px] text-muted">seconds (0 = automatic: no limit, or 1 hour for a plan with real starts and stops, less where a study needs it to end within 24 hours)</span>
        </div>
      </div>
      <label className="mt-2 flex items-center gap-2 text-[11px] text-text">
        <input
          type="checkbox"
          checked={!relaxedStarts}
          onChange={e => patch({ process_uc: e.target.checked ? 'auto' : 'relaxed' })}
          className="accent-accent"
        />
        Plan process units with real starts and stops
      </label>
      {relaxedStarts && (
        <p className="text-[10px] text-warn mt-1" data-testid="process-units-relaxed">
          Off: faster, but a plan can run a process unit below its minimum load, which it cannot do in reality.
          {draft.process_uc === 'relaxed' && ' If the site also has other units that must start and stop, such as a genset, this switch has no effect: everything is then planned with real starts and stops.'}
        </p>
      )}
      <p className="text-[10px] text-muted mt-1.5" data-testid="process-units-precision">
        With this on, process units (ammonia synthesis, for example) are planned to 0.01 %
        (0.1 % for a site with a long time window and for the options a study ranks) unless you set a MIP gap. If no such plan is found within the time limit,
        the result says so. A plan over every hour of a year is always made without real starts. One plan with real starts
        can take up to an hour, and a study with several options several hours. Set a time limit or switch real starts off
        for a quicker, less exact plan.
      </p>
      <p className="text-[10px] text-muted mt-1.5">
        The gap and the time limit count only with process units, or with a generator that has “Must start and stop” on.
        Tightening the gap can multiply solve time; loosening can leave dispatched
        units off that should be on.
      </p>
    </section>
  )
}

// ReliabilityAssumptions lives under the Network tab. Single field (VOLL) —
// when > 0 the backend injects a slack 'load_shedding' generator on every bus,
// so the LP can drop demand instead of failing when supply is tight.
// Exported so the reserve-margin field and its ★ caveat can be rendered (and
// tested) without mounting the whole settings page: this component is pure
// `(draft, patch)` with no hooks of its own.
export function ReliabilityAssumptions({
  draft, patch, goal = null, goalEdits = {}, onGoalEdits, unsaved, studyBasis, children, co2Limit = draft.co2_limit_t_per_yr,
}: {
  /** The stored CO₂ limit; without it, the draft's. */
  co2Limit?: number | null
  draft: SolverConfig
  /** The study basis table (DC chain 40b), on a study-chain template only. */
  studyBasis?: ReactNode
  /** Sub-blocks shown after the reserve margin (DC 22: Cover the loss of a unit). */
  children?: ReactNode
  /** Filled in from an Improve card and not saved yet (template-e2e 22). */
  unsaved?: { voll: boolean; goal: boolean }
  patch: (p: Partial<SolverConfig>) => void
  /** The stored goal with its fallbacks; without it, the draft's values. */
  goal?: ReliabilityGoal | null
  goalEdits?: GoalEdits
  /** Without it, a valid edit patches the draft directly. */
  onGoalEdits?: (e: GoalEdits) => void
}) {
  const [ownEdits, setOwnEdits] = useState<GoalEdits>({})
  const edits = onGoalEdits ? goalEdits : ownEdits
  // The ENS the run uses: the draft's, else the template's (an ENS of 0 or
  // none lets the template's stand; W3b-R PR1).
  const ensShown = draft.ens_cap_permyriad || goal?.ens_cap_permyriad.value
  const onEdits = onGoalEdits ?? ((e: GoalEdits) => {
    setOwnEdits(e)
    const { patch: p, error } = goalPatchFromEdits(e)
    if (!error) patch(p)
  })
  return (
    <section id="solver-voll" className="border border-border rounded">
      <div className="px-3 py-1.5 border-b border-border bg-panel text-[10px] font-semibold uppercase tracking-wide text-muted">
        Reliability — Value of Lost Load
        {unsaved?.voll && <NotSavedYet testId="solver-voll-unsaved" />}
      </div>
      <div className="p-3">
        <NumberField
          label="Value of Lost Load (VOLL)"
          unit="€/MWh"
          // `?? 0` for the same legacy-config defence as discount_rate
          // above — missing `voll` would render the field as
          // uncontrolled with React's warning.
          value={draft.voll ?? 0}
          step={100}
          onChange={v => patch({ voll: v })}
          hint="When > 0, a slack 'load_shedding' generator is added on every bus at this marginal_cost. Lets the LP drop demand instead of failing when supply is tight. Typical 3 000–10 000 €/MWh."
        />
        <p className="text-[10px] text-muted mt-2">
          Lost-load energy + cost surface in the Results → Lost load tab when
          this is set and the LP actually sheds.
        </p>

        {/* ── Reliability goal (W3b-R; adequacy spec §5.1) ───────── */}
        <div className="mt-3 pt-3 border-t border-border">
          <div id="solver-reliability-goal" data-testid="solver-reliability-goal"
            className="flex flex-col gap-2 mb-2">
            <span className="text-[10px] font-semibold uppercase tracking-wide text-muted">
              Reliability goal
              {unsaved?.goal && <NotSavedYet testId="solver-goal-unsaved" />}
            </span>
            <ReliabilityGoalEditor mode="expert"
              goal={goal ?? goalFromDraft(draft)} edits={edits} onChange={onEdits}
              co2Limit={co2Limit ?? null} cfeShare={draft.min_cfe_share ?? null} />
          </div>
          {/* DC chain 40b: the criteria the study chain judges, beside the goal they share. */}
          {ensTargetWarning(ensShown) && (
            <p className="text-[10px] text-danger mt-1">
              {ensTargetWarning(ensShown)}
            </p>
          )}
          <NumberField
            label="Per-zone ceiling multiple"
            unit="× target"
            value={draft.ens_zone_cap_multiple ?? 0}
            step={0.5}
            min={0}
            onChange={v => patch({ ens_zone_cap_multiple: v > 0 ? v : null })}
            hint="Optional backstop so no single zone (bus `country`) absorbs the whole allowance: each zone's unserved energy ≤ multiple × target on its OWN demand. 3× is a reasonable default. With every bus's country blank, this collapses into a second system cap (the solver log says so)."
          />
          {/* ── Firm capacity (planning reserve margin), Phase 8 §1 ── */}
          <NumberField
            label="Reserve margin"
            unit="fraction of peak"
            // `?? 0` and the `> 0 ? v : null` below mirror the ENS target
            // exactly: an unset knob is null on the wire (the backend's
            // `reserve_margin: float | None`), and 0 is the same thing said
            // out loud — the wrapper returns `user_fn` unchanged at ≤ 0.
            value={draft.reserve_margin ?? 0}
            step={0.05}
            // The schema's own bounds (`ge=0, le=5`). Clamping here is not a
            // duplicate of the backend check but its complement: an entry of
            // 9 is a typo, and a 422 three clicks later is a worse way to
            // learn that than a field that will not hold the number.
            min={0}
            max={5}
            onChange={v => patch({ reserve_margin: v > 0 ? v : null })}
            hint="Derated firm capacity must cover (1 + margin) x each active period's peak demand. 0.15 = 15%. 0 = off. Thermal units are credited at (1 - outage rate) x availability, must-take renewables at their mean output over the period's peak hours, storage with a duration haircut; a unit with neither outage data nor an availability profile is not credited at all and preflight says so."
          />
          {/* ★ The caveat is not decoration. A margin field with no caveat
              sells its own output as a reliability result: the standard is
              met by arithmetic over derating factors the user mostly did not
              enter, and nothing on this path samples an outage. */}
          <p
            className="text-[10px] text-muted mt-1"
            data-testid="reserve-margin-caveat-setting"
          >
            {RESERVE_MARGIN_CAVEAT}
          </p>
        </div>
        {/* DC chain 40b: the criteria the study chain judges, after the goal they share. */}
        {studyBasis && <div id="solver-study-basis" className="mt-3 pt-3 border-t border-border">{studyBasis}</div>}
        {children}

        {/* ── Demand-response tier (spec §4.4) — opt-in, never global ── */}
        <div className="mt-3 pt-3 border-t border-border">
          <NumberField
            label="Demand-response price"
            unit="€/MWh"
            value={draft.dsr_price_eur_per_mwh ?? 0}
            step={10}
            min={0}
            onChange={v => patch({ dsr_price_eur_per_mwh: v })}
            hint="Contracted compensation for voluntary load reduction — a RESOURCE, priced well below VOLL and never counted as unserved energy. 0 = off."
          />
          <NumberField
            label="DSR volume"
            unit="share of bus peak"
            value={draft.dsr_share_of_load ?? 0}
            step={0.05}
            min={0}
            max={1}
            onChange={v => patch({ dsr_share_of_load: v })}
            hint="Each opted-in bus gets DSR capacity = share × its peak load (e.g. 0.2 = 20%)."
          />
          <label className="flex flex-col gap-0.5 mt-1.5">
            <span className="text-[10px] text-muted">
              DSR buses (comma-separated; opt-in — the tier is never applied
              globally, and preflight warns where a bus already models
              flexibility)
            </span>
            <input
              className="bg-bg border border-border rounded px-2 py-1 text-xs font-mono text-text focus:outline-none focus:border-accent"
              value={(draft.dsr_buses ?? []).join(', ')}
              onChange={e => patch({
                dsr_buses: e.target.value.split(',').map(x => x.trim()).filter(Boolean),
              })}
              placeholder="bus1, bus2"
            />
          </label>
        </div>
      </div>
    </section>
  )
}

// N-1 Security-Constrained LOPF panel. When `sclopf` is on, the run routes through PyPSA's
// `optimize_security_constrained()`; the branch_outages list is built
// server-side from this card's four selectors:
//   1) include-all-lines checkbox
//   2) include-all-transformers checkbox
//   3) voltage threshold (kV) — every line/transformer whose higher-voltage
//      bus is ≥ threshold is auto-selected
//   4) two explicit pick lists (extra lines, extra transformers)
// The four selectors UNION at solve time, so the user can layer them.
export function SclopfPanel({
  draft, patch, n1On, onShowSwitch,
}: {
  draft: SolverConfig
  patch: (p: Partial<SolverConfig>) => void
  n1On: boolean
  /** Show the scope cards' N-1 security row (the one on/off). */
  onShowSwitch: () => void
}) {
  const currentProject = useUIStore(s => s.currentProject)
  const { data: lines = [] }        = useQuery({ queryKey: nk(currentProject, 'lines'),        queryFn: networkApi.getLines })
  const { data: transformers = [] } = useQuery({ queryKey: nk(currentProject, 'transformers'), queryFn: networkApi.getTransformers })
  const { data: buses = [] }        = useQuery({ queryKey: nk(currentProject, 'buses'),        queryFn: networkApi.getBuses })
  const [searchLines, setSearchLines]   = useState('')
  const [searchTrafos, setSearchTrafos] = useState('')

  // Resolve max v_nom per branch via its connected buses. Cached as a Map
  // so the filters below stay O(1) per row even on big networks.
  const busVnom = useMemo(() => {
    const m = new Map<string, number>()
    for (const b of buses as Array<{ name: string; v_nom: number }>) {
      m.set(b.name, Number(b.v_nom) || 0)
    }
    return m
  }, [buses])
  const lineMaxV = (l: { bus0: string; bus1: string }) =>
    Math.max(busVnom.get(l.bus0) ?? 0, busVnom.get(l.bus1) ?? 0)

  const thr = draft.sclopf_voltage_threshold_kv ?? 0

  // Auto-selected sets from the (a) all-flags and (b) threshold rules — the
  // backend resolver does this union too, but we mirror it here so the user
  // can see which rows are already covered. Greyed-out checkboxes mean
  // "already included via another rule".
  const autoLines = useMemo(() => {
    const s = new Set<string>()
    const ls = lines as Array<{ name: string; bus0: string; bus1: string }>
    if (draft.sclopf_include_all_lines) ls.forEach(l => s.add(l.name))
    if (thr > 0) for (const l of ls) if (lineMaxV(l) >= thr) s.add(l.name)
    return s
  }, [lines, draft.sclopf_include_all_lines, thr, busVnom])
  const autoTrafos = useMemo(() => {
    const s = new Set<string>()
    const ts = transformers as Array<{ name: string; bus0: string; bus1: string }>
    if (draft.sclopf_include_all_transformers) ts.forEach(t => s.add(t.name))
    if (thr > 0) for (const t of ts) if (lineMaxV(t) >= thr) s.add(t.name)
    return s
  }, [transformers, draft.sclopf_include_all_transformers, thr, busVnom])

  const filteredLines  = useMemo(() =>
    (lines as Array<{ name: string; bus0: string; bus1: string }>)
      .filter(l => !searchLines || l.name.toLowerCase().includes(searchLines.toLowerCase())),
    [lines, searchLines])
  const filteredTrafos = useMemo(() =>
    (transformers as Array<{ name: string; bus0: string; bus1: string }>)
      .filter(t => !searchTrafos || t.name.toLowerCase().includes(searchTrafos.toLowerCase())),
    [transformers, searchTrafos])

  const totalResolved = autoLines.size + autoTrafos.size
    + (draft.sclopf_extra_lines ?? []).filter(n => !autoLines.has(n)).length
    + (draft.sclopf_extra_transformers ?? []).filter(n => !autoTrafos.has(n)).length

  const toggleExtraLine = (name: string) => {
    const cur = draft.sclopf_extra_lines ?? []
    patch({ sclopf_extra_lines: cur.includes(name)
      ? cur.filter(n => n !== name)
      : [...cur, name] })
  }
  const toggleExtraTrafo = (name: string) => {
    const cur = draft.sclopf_extra_transformers ?? []
    patch({ sclopf_extra_transformers: cur.includes(name)
      ? cur.filter(n => n !== name)
      : [...cur, name] })
  }

  return (
    <section id="solver-sclopf-panel" className="border-t border-border pt-4">
      <div className="flex items-center gap-2 mb-1">
        <h3 className="text-h3 font-semibold text-text tracking-[-0.005em]">N-1 security (contingency constraints)</h3>
      </div>
      <p className="text-[11px] text-muted mb-3">
        Adds one constraint per (contingency × monitored branch) so no branch is
        overloaded even if a selected branch is out. Uses PyPSA's
        <code> n.optimize.optimize_security_constrained</code>. Only fires when
        <code> mode == "lopf"</code>. Each extra contingency adds rows per
        snapshot — keep the set focused for big networks.
      </p>

      <p data-testid="sclopf-state" className="text-xs mb-3">
        <span className="font-semibold">{n1On ? 'On' : 'Off'}:</span>{' '}
        {n1On ? 'N-1 security is applied in each solve.' : 'N-1 security is not applied in a solve.'}{' '}
        Switch it under{' '}
        <button type="button" data-testid="sclopf-show-switch" onClick={onShowSwitch}
          className="text-link underline underline-offset-2 hover:text-accent">
          What the Run computes › N-1 security ›
        </button>
        {' '}Choose the branches to check here.
      </p>
      <p className="text-[10.5px] text-muted mb-3">
        Used when N-1 security is on (What the Run computes).
      </p>

      <div className="flex flex-col gap-3">
        {/* ── Coarse selectors ──────────────────────────────────── */}
        <div className="border border-border rounded">
          <div className="px-3 py-1.5 border-b border-border bg-panel text-[10px] font-semibold uppercase tracking-wide text-muted">
            Default outage set
          </div>
          <div className="grid grid-cols-3 gap-3 p-3 items-start">
            <label className="flex items-center gap-2 cursor-pointer">
              <input type="checkbox" checked={draft.sclopf_include_all_lines}
                onChange={e => patch({ sclopf_include_all_lines: e.target.checked })}
                className="accent-accent" />
              <span className="text-xs text-text">Include all lines
                <span className="block text-[10px] text-muted">{(lines as unknown[]).length} on this network</span>
              </span>
            </label>
            <label className="flex items-center gap-2 cursor-pointer">
              <input type="checkbox" checked={draft.sclopf_include_all_transformers}
                onChange={e => patch({ sclopf_include_all_transformers: e.target.checked })}
                className="accent-accent" />
              <span className="text-xs text-text">Include all transformers
                <span className="block text-[10px] text-muted">{(transformers as unknown[]).length} on this network</span>
              </span>
            </label>
            <NumberField
              label="Voltage threshold"
              unit="kV"
              value={draft.sclopf_voltage_threshold_kv ?? 0}
              step={1}
              onChange={v => patch({ sclopf_voltage_threshold_kv: v })}
              hint="Lines / transformers whose higher-voltage bus is ≥ this value are auto-included as contingencies. 0 disables this rule. Typical: only stress-test the EHV / HV grid (e.g. 220 kV)."
            />
          </div>
        </div>

        {/* ── Resolved-set summary ──────────────────────────────── */}
        <div className="px-3 py-2 bg-panel border border-border rounded text-[11px] text-muted">
          <span className="font-medium text-text">Resolved contingencies: {totalResolved}</span>
          {totalResolved === 0 && n1On && (
            <span className="ml-2 text-danger">— pick at least one source above, or switch N-1 security off under What the Run computes.</span>
          )}
          {totalResolved > 200 && (
            <span className="ml-2 text-warn">— large set, the LP may be slow.</span>
          )}
        </div>

        {/* ── Contingency scope (myopic-only) ───────────────────── */}
        {/* This dropdown only affects runs where solve_strategy == "myopic".
            On the full-horizon SCLOPF path there's only one snapshot window
            anyway, so the choice is irrelevant. We still render it whenever
            SCLOPF is enabled, with a hint saying it kicks in under myopic. */}
        <div className="border border-border rounded">
          <div className="px-3 py-1.5 border-b border-border bg-panel text-[10px] font-semibold uppercase tracking-wide text-muted">
            Contingency scope (myopic strategy)
          </div>
          <div className="p-3 flex flex-col gap-2">
            <label className="text-[11px] text-muted">
              When myopic foresight is active, choose how N-1 security constraints
              apply across each iteration's snapshot window:
            </label>
            <select
              value={draft.sclopf_scope ?? 'horizon'}
              onChange={e => patch({ sclopf_scope: e.target.value as 'horizon' | 'current_period' })}
              className="bg-bg border border-border rounded px-2 py-1.5 text-[12px] text-text w-full"
            >
              <option value="horizon">
                Horizon — N-1 on every snapshot (current + future representatives)
              </option>
              <option value="current_period">
                Current period — N-1 only on current-period hourly snapshots
              </option>
            </select>
            <p className="text-[10px] text-muted leading-snug">
              <span className="font-medium text-text">Horizon</span> (default,
              safer): contingency constraints apply to current-period hourly
              snapshots AND any future-period representative slice from
              limited foresight. Matches the TSO "N-1 must always hold"
              convention. The LP grows with the iteration's full snapshot
              count.
              <br />
              <span className="font-medium text-text">Current period</span>:
              the contingency LP for each iteration drops future-period snapshots
              entirely — only current-period hourly snapshots get N-1
              constraints. Faster, but limited foresight has no effect during
              those iterations.
            </p>
            {draft.sclopf_scope === 'current_period' && draft.solve_strategy === 'myopic' && (
              <div className="text-[10px] text-warn bg-warn/10 border border-warn/30 rounded px-2 py-1">
                ⚠ Future-period representative snapshots are dropped from each
                iteration's contingency LP. Capacity decisions in each myopic
                iteration see ONLY that period's actual hourly load — no
                forward-looking demand growth from limited foresight.
              </div>
            )}
            {draft.solve_strategy !== 'myopic' && (
              <div className="text-[10px] text-muted italic">
                Applies only when <code>solve_strategy = "myopic"</code> is set
                above. Ignored on the full-horizon solve.
              </div>
            )}
          </div>
        </div>

        {/* ── Explicit picks ───────────────────────────────────── */}
        <div className="grid grid-cols-2 gap-3">
          <div className="border border-border rounded min-w-0">
            <div className="px-3 py-1.5 border-b border-border bg-panel text-[10px] font-semibold uppercase tracking-wide text-muted flex items-center gap-2">
              <span className="flex-1 min-w-0 truncate">Extra lines</span>
              <input value={searchLines} placeholder="search…"
                onChange={e => setSearchLines(e.target.value)}
                className="bg-bg border border-border rounded px-1.5 py-0.5 text-[10px] w-20 min-w-0 shrink" />
            </div>
            <div className="max-h-64 overflow-y-auto p-2">
              {filteredLines.length === 0 ? (
                <p className="text-[10px] text-muted italic px-1">No lines.</p>
              ) : filteredLines.map(l => {
                const inAuto = autoLines.has(l.name)
                const inExtra = (draft.sclopf_extra_lines ?? []).includes(l.name)
                return (
                  <label key={l.name}
                    className={`flex items-center gap-1.5 py-0.5 px-1 text-[11px] cursor-pointer hover:bg-panel rounded ${inAuto ? 'opacity-60' : ''}`}
                    title={inAuto ? 'Already included via the rules above' : undefined}>
                    <input type="checkbox" checked={inAuto || inExtra}
                      disabled={inAuto}
                      onChange={() => toggleExtraLine(l.name)}
                      className="accent-accent" />
                    <span className="font-mono truncate flex-1">{l.name}</span>
                    <span className="text-[9px] text-muted shrink-0">{lineMaxV(l).toFixed(0)} kV</span>
                  </label>
                )
              })}
            </div>
          </div>

          <div className="border border-border rounded min-w-0">
            <div className="px-3 py-1.5 border-b border-border bg-panel text-[10px] font-semibold uppercase tracking-wide text-muted flex items-center gap-2">
              <span className="flex-1 min-w-0 truncate">Extra transformers</span>
              <input value={searchTrafos} placeholder="search…"
                onChange={e => setSearchTrafos(e.target.value)}
                className="bg-bg border border-border rounded px-1.5 py-0.5 text-[10px] w-20 min-w-0 shrink" />
            </div>
            <div className="max-h-64 overflow-y-auto p-2">
              {filteredTrafos.length === 0 ? (
                <p className="text-[10px] text-muted italic px-1">No transformers.</p>
              ) : filteredTrafos.map(t => {
                const inAuto = autoTrafos.has(t.name)
                const inExtra = (draft.sclopf_extra_transformers ?? []).includes(t.name)
                return (
                  <label key={t.name}
                    className={`flex items-center gap-1.5 py-0.5 px-1 text-[11px] cursor-pointer hover:bg-panel rounded ${inAuto ? 'opacity-60' : ''}`}
                    title={inAuto ? 'Already included via the rules above' : undefined}>
                    <input type="checkbox" checked={inAuto || inExtra}
                      disabled={inAuto}
                      onChange={() => toggleExtraTrafo(t.name)}
                      className="accent-accent" />
                    <span className="font-mono truncate flex-1">{t.name}</span>
                    <span className="text-[9px] text-muted shrink-0">{lineMaxV(t).toFixed(0)} kV</span>
                  </label>
                )
              })}
            </div>
          </div>
        </div>
      </div>
    </section>
  )
}

// Stage 2 — post-solve AC Power Flow panel: the slack-bus override and the
// Newton-Raphson tolerance. Whether Stage 2 runs at all is the scope's call
// (What the Run computes › Load flow, W4b): this panel shows it read-only, and
// the one Run (the header Run) chains it after the solve.
export function Stage2Panel({
  draft, patch, loadFlowOn, onShowSwitch,
}: {
  draft: SolverConfig
  patch: (p: Partial<SolverConfig>) => void
  loadFlowOn: boolean
  /** Show the scope cards' Load flow row (the one on/off). */
  onShowSwitch: () => void
}) {
  const currentProject = useUIStore(s => s.currentProject)
  const { data: buses = [] } = useQuery({ queryKey: nk(currentProject, 'buses'), queryFn: networkApi.getBuses })

  // Slack-bus options. Empty value ⇒ the generator marked Slack, or else the first in service.
  const busOptions = useMemo(
    () => (buses as Array<{ name: string }>).map(b => b.name).sort(),
    [buses],
  )

  return (
    <section>
      <h3 className="text-h3 font-semibold text-text tracking-[-0.005em] mb-2.5">Stage 2: AC Power Flow</h3>
      <p className="text-xs text-muted mb-3">
        After the solve, fix the optimal dispatch and run a
        non-linear Newton-Raphson AC power flow per snapshot to recover real
        voltages, reactive power, and physical line losses. Each snapshot
        solves independently; non-converged snapshots are flagged in the
        LoadFlow tab and on the canvas.
      </p>

      <p data-testid="stage2-state" className="text-xs mb-3">
        <span className="font-semibold">{loadFlowOn ? 'On' : 'Off'}:</span>{' '}
        {loadFlowOn
          ? 'AC power flow runs after each solve.'
          : 'AC power flow does not run after a solve.'}{' '}
        Switch it under{' '}
        <button type="button" data-testid="stage2-show-switch" onClick={onShowSwitch}
          className="text-link underline underline-offset-2 hover:text-accent">
          What the Run computes › Load flow ›
        </button>
      </p>

      <div className="grid grid-cols-2 gap-3 mb-3">
        <div className="flex flex-col gap-0.5">
          <label className="text-[11px] text-muted">
            Slack bus
          </label>
          <select
            value={draft.ac_pf_slack_bus ?? ''}
            onChange={e => patch({ ac_pf_slack_bus: e.target.value })}
            className="px-2 py-1 border border-border rounded text-xs bg-bg"
          >
            <option value="">— Auto —</option>
            {busOptions.map(b => <option key={b} value={b}>{b}</option>)}
          </select>
          <span className="text-[10px] text-muted">
            Auto: each electrical island uses its generator marked Slack, or else its first one in service. A bus you
            choose needs a generator in service.
          </span>
        </div>
        <div className="flex flex-col gap-0.5">
          <label className="text-[11px] text-muted">
            Tolerance (x_tol)
          </label>
          <input
            type="number"
            step="any"
            min={0}
            value={draft.ac_pf_x_tol ?? 1e-6}
            onChange={e => {
              const v = parseFloat(e.target.value)
              patch({ ac_pf_x_tol: Number.isFinite(v) && v > 0 ? v : 1e-6 })
            }}
            className="px-2 py-1 border border-border rounded text-xs bg-bg font-mono"
          />
          <span className="text-[10px] text-muted">
            Newton-Raphson convergence threshold. Default 1e-6.
          </span>
        </div>
      </div>
    </section>
  )
}


// Small numeric input with label + unit + (?) tooltip. Local to this file
// because it has slightly different sizing than the generic NumInput used
// in the right Properties panel — denser, full-width, two-line layout.
// `min`/`max` are OPTIONAL and clamp on the way out, not just on the input
// element. The HTML attributes alone are cosmetic here: a typed out-of-range
// value still fires onChange and still reaches the store, so a field with only
// `min={0}` would happily ship -1 to the backend. Callers that pass bounds get
// a value guaranteed inside them; callers that pass none behave exactly as
// before.
function NumberField({
  label, unit, value, step, onChange, hint, min, max,
}: {
  label: string
  unit?: string
  value: number
  step?: number
  onChange: (v: number) => void
  hint?: string
  min?: number
  max?: number
}) {
  return (
    <label className="flex flex-col gap-1">
      <span className="text-[10px] text-muted">
        {hint ? (
          <span className="inline-flex items-baseline gap-1" title={hint}>
            {label}{unit ? ` (${unit})` : ''}
            <span className="text-[9px] text-muted/60 cursor-help">ⓘ</span>
          </span>
        ) : (
          <>{label}{unit ? ` (${unit})` : ''}</>
        )}
      </span>
      <input
        type="number"
        value={value}
        step={step ?? 0.01}
        min={min}
        max={max}
        onChange={e => {
          const raw = parseFloat(e.target.value)
          let v = Number.isFinite(raw) ? raw : 0
          if (min !== undefined) v = Math.max(min, v)
          if (max !== undefined) v = Math.min(max, v)
          onChange(v)
        }}
        className="px-2 py-1 border border-border rounded text-xs font-mono bg-bg focus:outline-none focus:border-accent"
      />
    </label>
  )
}

// ─────────────────────────────────────────────────────────────────────────────
// Clustering section. Lives in the General tab. Lets the user pre-process the
// in-memory network by mapping buses to clusters BEFORE the LP. Four modes:
//   • nodal   — no clustering (network is left alone)
//   • zone    — one cluster per `country` value on n.buses (zonal market view)
//   • region  — one cluster per electrical sub-network (connected component
//               on the passive-branch graph: lines + transformers)
//   • custom  — pick a PyPSA algorithm and tune its parameters
//
// "Apply clustering…" asks first (R1-single-run): Confirm calls POST
// /api/network/cluster, which mutates the in-memory network (the network
// middleware pushes an undo snapshot and clears the solve results) and
// triggers full cache invalidation so the canvas and tables refresh to the
// reduced topology. The done line's next step is the one gated Run.
// ─────────────────────────────────────────────────────────────────────────────

type ClusterMode = 'nodal' | 'zone' | 'region' | 'custom'
type ClusterAlgorithm = 'kmeans' | 'hac' | 'greedy_modularity' | 'stubs'

interface KmeansOpts {
  n_init: number
  max_iter: number
  tol: number
  random_state: number
}
interface HacOpts {
  affinity: 'euclidean' | 'l1' | 'l2' | 'manhattan' | 'cosine'
  linkage: 'ward' | 'complete' | 'average' | 'single'
  feature_source: 'none' | 'renewable_cf'
}
interface StubsOpts {
  matching_attrs: string[]
}
interface ClusterRequest {
  mode: ClusterMode
  algorithm?: ClusterAlgorithm
  n_clusters?: number
  weighting?: 'uniform' | 'load'
  kmeans?: KmeansOpts
  hac?: HacOpts
  stubs?: StubsOpts
}

const DEFAULT_CLUSTER_REQ: ClusterRequest = {
  mode: 'nodal',
  algorithm: 'kmeans',
  n_clusters: 50,
  weighting: 'load',
  kmeans: { n_init: 10, max_iter: 300, tol: 1e-4, random_state: 0 },
  hac:    { affinity: 'euclidean', linkage: 'ward', feature_source: 'none' },
  stubs:  { matching_attrs: [] },
}

export function ClusteringSection() {
  const qc = useQueryClient()
  const currentProject = useUIStore(s => s.currentProject)
  const requestRunSolve = useUIStore(s => s.requestRunSolve)
  const { data: buses = [] } = useQuery({ queryKey: nk(currentProject, 'buses'), queryFn: networkApi.getBuses })
  const [req, setReq] = useState<ClusterRequest>(DEFAULT_CLUSTER_REQ)
  const [confirming, setConfirming] = useState(false)
  // The done line, pinned to the network revision and undo depth it left.
  // The next network edit clears it; an undo (revision moves, depth drops)
  // turns it into "Clustering undone." A Save keeps the revision, so it stays.
  const [done, setDone] = useState<{ text: string; rev?: number; depth: number } | null>(null)
  const [undone, setUndone] = useState(false)
  const undoInfoQuery = (project: string | null) =>
    ({ queryKey: nk(project, 'undoInfo'), queryFn: networkApi.undoInfo, staleTime: 0 })
  const { data: undoInfo } = useQuery(undoInfoQuery(currentProject))
  useEffect(() => {
    if (!done || undoInfo?.network_revision == null) return
    // The read right after clustering failed: pin to the next poll instead.
    if (done.rev == null) { setDone({ ...done, rev: undoInfo.network_revision, depth: undoInfo.depth }); return }
    if (undoInfo.network_revision === done.rev) return
    setUndone(undoInfo.depth < done.depth)
    setDone(null)
  }, [done, undoInfo])

  // Context counts surfaced above the form: tells the user what they're
  // working with before they pick a mode. Counts come from /buses (already
  // cached for the canvas), so this is free.
  const busArr = buses as Array<{ name: string; country?: string; sub_network?: string }>
  const nBuses = busArr.length
  const nCountries = new Set(busArr.map(b => b.country || '—')).size
  // Exclude empty labels so the count reflects only manually-assigned regions.
  // Without this filter, the catch-all "—" bucket inflates the count by 1
  // whenever any bus is blank (typical case on a freshly-imported network).
  const nSubNets = new Set(
    busArr.map(b => (b.sub_network ?? '').trim()).filter(v => v !== '')
  ).size

  const apply = useMutation({
    mutationFn: () => networkApi.applyClustering(req),
    onSuccess: async (res: { bus_count: number; line_count: number; message: string }) => {
      // Clustering reshapes the CURRENT project's network — every component
      // table + result is stale. Scope to this project's network roots (which
      // include `results`) rather than a bare `invalidateQueries()` that nuked
      // every resident project's cache; other open projects survive for B8.
      invalidateNetworkQueries(qc, useUIStore.getState().currentProject)
      setConfirming(false)
      setUndone(false)
      const text = `Clustered to ${res.bus_count} bus${res.bus_count === 1 ? '' : 'es'} · solve results cleared`
      const info = await qc.fetchQuery(undoInfoQuery(useUIStore.getState().currentProject))
        .catch(() => undefined)
      setDone({ text, rev: info?.network_revision ?? undefined, depth: info?.depth ?? 0 })
    },
    onError: (e: { response?: { data?: { detail?: string } } } | Error) => {
      const msg = (e as { response?: { data?: { detail?: string } } }).response?.data?.detail
                ?? (e as Error).message
      setConfirming(false)
      toast.error(`Clustering failed: ${msg}`)
    },
  })

  // A new choice makes the last done line stale.
  const setMode = (m: ClusterMode) => { setDone(null); setUndone(false); setReq(r => ({ ...r, mode: m })) }
  const setAlgorithm = (a: ClusterAlgorithm) => setReq(r => ({ ...r, algorithm: a }))
  const patchK = (p: Partial<KmeansOpts>) => setReq(r => ({ ...r, kmeans: { ...r.kmeans!, ...p } }))
  const patchH = (p: Partial<HacOpts>) => setReq(r => ({ ...r, hac:    { ...r.hac!,    ...p } }))
  const patchS = (p: Partial<StubsOpts>) => setReq(r => ({ ...r, stubs:  { ...r.stubs!,  ...p } }))

  const modeDesc: Record<ClusterMode, string> = {
    nodal:  `Keep the network as-is (${nBuses} buses).`,
    zone:   `One cluster per country (${nCountries} distinct, requires bus.country to be set).`,
    region: `One cluster per sub-network. Buses with the same sub-network collapse together; blank values auto-fill from electrical connectivity. ${nSubNets === 0 ? 'No manual labels yet — full auto-determination.' : `${nSubNets} manual label${nSubNets === 1 ? '' : 's'}, rest auto-determined.`}`,
    custom: 'Pick a PyPSA clustering algorithm and target cluster count.',
  }

  const showCustom = req.mode === 'custom'
  const clusterInto =
    req.mode === 'zone' ? `into ${nCountries} by country`
    : req.mode === 'region' ? 'by sub-network'
    : req.algorithm === 'stubs' ? 'by merging stub buses'
    : `into ${req.n_clusters} (${req.algorithm})`
  const algoNeedsN = showCustom && req.algorithm !== 'stubs'

  return (
    <section className="border border-border rounded">
      <div className="px-3 py-1.5 border-b border-border bg-panel">
        <div className="text-xs font-semibold text-text">Clustering</div>
        <div className="text-[10px] text-muted">
          Pre-LP topology reduction · current: {nBuses} buses · {nSubNets} manual sub-net label{nSubNets === 1 ? '' : 's'} · {nCountries} {nCountries === 1 ? 'country' : 'countries'}
        </div>
      </div>
      <div className="p-3 flex flex-col gap-3">
        {/* Mode picker */}
        <div className="flex flex-col gap-1.5">
          {(['nodal', 'zone', 'region', 'custom'] as const).map(m => (
            <label key={m} className={`flex items-start gap-2 cursor-pointer p-2 border rounded ${
              req.mode === m ? 'border-accent bg-accent/5' : 'border-border hover:bg-panel'
            }`}>
              <input
                type="radio" name="cluster_mode" value={m} checked={req.mode === m}
                onChange={() => setMode(m)}
                className="mt-0.5 accent-accent"
              />
              <div className="min-w-0">
                <div className="text-xs font-medium text-text capitalize">{m}</div>
                <div className="text-[10px] text-muted">{modeDesc[m]}</div>
              </div>
            </label>
          ))}
        </div>

        {/* Custom-mode: algorithm picker + per-algo params */}
        {showCustom && (
          <div className="border-t border-border pt-3 flex flex-col gap-3">
            <div className="flex items-center gap-2">
              <label className="text-[11px] text-muted w-20">Algorithm</label>
              <select
                value={req.algorithm}
                onChange={e => setAlgorithm(e.target.value as ClusterAlgorithm)}
                className="flex-1 px-2 py-1 border border-border rounded text-xs bg-bg"
              >
                <option value="kmeans">k-means — spatial, ignores topology</option>
                <option value="hac">HAC — topology-constrained agglomerative</option>
                <option value="greedy_modularity">Greedy modularity — community detection</option>
                <option value="stubs">Stubs — fold dead-ends (no target count)</option>
              </select>
            </div>

            {algoNeedsN && (
              <div className="flex items-center gap-2">
                <label className="text-[11px] text-muted w-20">Target N</label>
                <input
                  type="number" min={1} max={Math.max(1, nBuses)} step={1}
                  value={req.n_clusters ?? 50}
                  onChange={e => setReq(r => ({ ...r, n_clusters: Math.max(1, Math.min(nBuses || 1, parseInt(e.target.value || '50', 10) || 50)) }))}
                  className="bg-bg border border-border rounded px-2 py-1 text-xs font-mono w-24"
                />
                <span className="text-[10px] text-muted">final cluster count (≤ {nBuses})</span>
              </div>
            )}

            {/* Bus weighting — applies to k-means; HAC/modularity ignore it. */}
            {req.algorithm === 'kmeans' && (
              <div className="flex items-center gap-2">
                <label className="text-[11px] text-muted w-20">Weighting</label>
                <select
                  value={req.weighting ?? 'load'}
                  onChange={e => setReq(r => ({ ...r, weighting: e.target.value as 'uniform' | 'load' }))}
                  className="flex-1 px-2 py-1 border border-border rounded text-xs bg-bg"
                >
                  <option value="load">By peak load (sum of the demand on each bus)</option>
                  <option value="uniform">Uniform (every bus weighted 1)</option>
                </select>
              </div>
            )}

            {/* k-means params */}
            {req.algorithm === 'kmeans' && (
              <div className="grid grid-cols-2 gap-2">
                <label className="flex flex-col gap-0.5">
                  <span className="text-[11px] text-muted">n_init</span>
                  <input type="number" min={1} step={1}
                    value={req.kmeans?.n_init ?? 10}
                    onChange={e => patchK({ n_init: Math.max(1, parseInt(e.target.value || '10', 10) || 10) })}
                    className="px-2 py-1 border border-border rounded text-xs font-mono bg-bg" />
                </label>
                <label className="flex flex-col gap-0.5">
                  <span className="text-[11px] text-muted">max_iter</span>
                  <input type="number" min={1} step={1}
                    value={req.kmeans?.max_iter ?? 300}
                    onChange={e => patchK({ max_iter: Math.max(1, parseInt(e.target.value || '300', 10) || 300) })}
                    className="px-2 py-1 border border-border rounded text-xs font-mono bg-bg" />
                </label>
                <label className="flex flex-col gap-0.5">
                  <span className="text-[11px] text-muted">tol</span>
                  <input type="number" min={0} step="any"
                    value={req.kmeans?.tol ?? 1e-4}
                    onChange={e => patchK({ tol: Math.max(0, parseFloat(e.target.value || '1e-4') || 1e-4) })}
                    className="px-2 py-1 border border-border rounded text-xs font-mono bg-bg" />
                </label>
                <label className="flex flex-col gap-0.5">
                  <span className="text-[11px] text-muted">random_state</span>
                  <input type="number" step={1}
                    value={req.kmeans?.random_state ?? 0}
                    onChange={e => patchK({ random_state: parseInt(e.target.value || '0', 10) || 0 })}
                    className="px-2 py-1 border border-border rounded text-xs font-mono bg-bg" />
                </label>
              </div>
            )}

            {/* HAC params */}
            {req.algorithm === 'hac' && (
              <div className="grid grid-cols-2 gap-2">
                <label className="flex flex-col gap-0.5">
                  <span className="text-[11px] text-muted">affinity</span>
                  <select
                    value={req.hac?.affinity ?? 'euclidean'}
                    onChange={e => patchH({ affinity: e.target.value as HacOpts['affinity'] })}
                    className="px-2 py-1 border border-border rounded text-xs bg-bg"
                  >
                    {(['euclidean', 'l1', 'l2', 'manhattan', 'cosine'] as const).map(o =>
                      <option key={o} value={o}>{o}</option>)}
                  </select>
                </label>
                <label className="flex flex-col gap-0.5">
                  <span className="text-[11px] text-muted">linkage</span>
                  <select
                    value={req.hac?.linkage ?? 'ward'}
                    onChange={e => patchH({ linkage: e.target.value as HacOpts['linkage'] })}
                    className="px-2 py-1 border border-border rounded text-xs bg-bg"
                  >
                    {(['ward', 'complete', 'average', 'single'] as const).map(o =>
                      <option key={o} value={o}>{o}</option>)}
                  </select>
                </label>
                <label className="flex flex-col gap-0.5 col-span-2">
                  <span className="text-[11px] text-muted">feature source</span>
                  <select
                    value={req.hac?.feature_source ?? 'none'}
                    onChange={e => patchH({ feature_source: e.target.value as HacOpts['feature_source'] })}
                    className="px-2 py-1 border border-border rounded text-xs bg-bg"
                  >
                    <option value="none">None — equal similarity (uniform feature)</option>
                    <option value="renewable_cf">Renewable CF — wind/solar availability time series</option>
                  </select>
                  <span className="text-[10px] text-muted">
                    With <code>ward</code> linkage only <code>euclidean</code> affinity is accepted.
                  </span>
                </label>
              </div>
            )}

            {/* Stubs params */}
            {req.algorithm === 'stubs' && (
              <div className="flex flex-col gap-1">
                <span className="text-[11px] text-muted">Match attributes (only fold a stub into its neighbour if they agree on every selected attribute)</span>
                <div className="flex flex-wrap gap-2">
                  {(['v_nom', 'carrier', 'country', 'sub_network'] as const).map(attr => {
                    const on = (req.stubs?.matching_attrs ?? []).includes(attr)
                    return (
                      <label key={attr} className={`flex items-center gap-1 px-2 py-1 border rounded text-[11px] cursor-pointer ${
                        on ? 'bg-accent/10 border-accent/40 text-accent' : 'border-border text-muted hover:text-text'
                      }`}>
                        <input
                          type="checkbox" checked={on}
                          onChange={() => patchS({
                            matching_attrs: on
                              ? (req.stubs?.matching_attrs ?? []).filter(a => a !== attr)
                              : [...(req.stubs?.matching_attrs ?? []), attr],
                          })}
                          className="accent-accent"
                        />
                        <code>{attr}</code>
                      </label>
                    )
                  })}
                </div>
              </div>
            )}
          </div>
        )}

        {/* Apply — separate from "Save settings" because clustering mutates the
            in-memory network (not the solver config). Disabled in nodal mode
            (would be a no-op). */}
        <div className="border-t border-border pt-3 flex items-center gap-2">
          <button
            onClick={() => setConfirming(true)}
            disabled={apply.isPending || req.mode === 'nodal'}
            className="flex-1 px-3 py-1.5 bg-accent text-white rounded text-xs font-medium hover:bg-accent/90 disabled:opacity-40"
          >
            {apply.isPending ? 'Clustering…' : 'Apply clustering…'}
          </button>
          <button
            onClick={() => setReq(DEFAULT_CLUSTER_REQ)}
            className="px-3 py-1.5 border border-border rounded text-xs text-muted hover:text-text"
          >
            Reset
          </button>
        </div>
        {done && (
          <div data-testid="clustering-done" role="status"
            className="flex items-center gap-2 px-2 py-1.5 border border-accent/40 bg-accent/5 rounded text-[11px] text-text">
            <span className="flex-1 min-w-0">{done.text}</span>
            {/* The one gated Run (as RunFromReadiness), never a second solve path. */}
            <button type="button" onClick={() => { setDone(null); requestRunSolve() }}
              className="text-link font-medium underline underline-offset-2 hover:text-accent">
              Run the solve ›
            </button>
          </div>
        )}
        {undone && (
          <p data-testid="clustering-undone" role="status" className="text-[11px] text-muted">Clustering undone.</p>
        )}
        <p className="text-[10px] text-muted">
          Clustering replaces the network with the reduced topology and clears
          the solve results. Undo (Ctrl+Z) reverts it; save the project (header → Save) to keep it.
        </p>
        <ConfirmDialog
          open={confirming}
          title="Apply clustering?"
          message={<>
            Cluster {nBuses} bus{nBuses === 1 ? '' : 'es'} {clusterInto}? This clears any solve results.
            You can undo it with Ctrl+Z.
          </>}
          confirmLabel="Apply clustering"
          pending={apply.isPending}
          onConfirm={() => apply.mutate()}
          onCancel={() => setConfirming(false)}
        />
      </div>
    </section>
  )
}

/**
 * The body this form PUTs to /simulation/solver_config: only the fields the
 * user changed against `baseline` (null = nothing changed), or — with no
 * baseline (shouldn't happen post-hydration) — the full payload.
 *
 * `commercial` is NEVER sent: this form has no commercial controls, and the
 * commercial config has its own editors and routes (the value-flow config its
 * own If-Match route). Sending a stale copy would replace their edits
 * (IC P3 WP3.5, plan C7).
 *
 * CAUTION: nested-object fields (`solver_options`, `load_scalers_by_carrier`,
 * `capex_budget_per_period`) are diffed at the top level — if ANY sub-key
 * changes here, the entire object is sent and replaces whatever was on the
 * backend. Today each nested object has a single editor (solver_options only
 * here, the others only in ModelHorizon), so there's no overlap. If a future
 * feature lets two pages edit sub-keys of the SAME nested object, this
 * whole-replace semantics will silently wipe one side's edits.
 */
export function solverSettingsSaveBody(
  next: SolverConfig, baseline: SolverConfig | null,
): Partial<SolverConfig> | null {
  const nextAsRec = next as unknown as Record<string, unknown>
  if (!baseline) {
    const { commercial: _omit, ...rest } = next
    void _omit
    return rest
  }
  // JSON-equality handles nested objects consistently because the baseline
  // was cloned via JSON at hydration (key order preserved).
  const baselineAsRec = baseline as unknown as Record<string, unknown>
  const diff: Record<string, unknown> = {}
  for (const key of Object.keys(next)) {
    if (key === 'commercial') continue
    if (JSON.stringify(nextAsRec[key]) !== JSON.stringify(baselineAsRec[key])) {
      diff[key] = nextAsRec[key]
    }
  }
  return Object.keys(diff).length === 0 ? null : diff as Partial<SolverConfig>
}
