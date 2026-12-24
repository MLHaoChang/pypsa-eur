// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
// Coherence 07b (DC-COH-D3 (a)): the one "Grid connection" card of section 3, Guided and Expert. The
// connection's facts, the limit per period, and the one verdict line (the backend's one count) with the
// link to the scorecard, the deep view. The opener is `showGridReadiness`: mode-aware, request-then-scroll,
// with the Back pill naming where the user came from.
import type { ReactNode } from 'react'
import { openFaultLevelEditor, showGridReadiness } from '../../layout/flowNavigation'
import { summaryText, useGridReadiness, type ScorecardMode } from './GridReadinessScorecard'
import { usePocFaultBuses } from './ConnectionLimits'
import { CONNECTION_WORDS } from './gridConnectionWords'

/** The "Open the scorecard ›" link every reader of the count carries. */
export function OpenScorecardLink({ testId, className = '' }: { testId: string; className?: string }) {
  return (
    <button type="button" data-testid={testId} onClick={showGridReadiness}
      className={`text-link underline underline-offset-2 hover:text-accent ${className}`}>
      {CONNECTION_WORDS.openScorecard}
    </button>
  )
}

function Fact({ label, value, testId }: { label: string; value: string; testId: string }) {
  return (
    <li data-testid={testId} className="text-[12px]">
      <span className="text-muted">{label}:</span> <span className="text-text">{value}</span>
    </li>
  )
}

/** `limits`: the connection-limit rows, one per import link and period (Guided adds Edit; Expert's editor
 *  sits below the card). `connectionType`: the site's words for how it connects. `offGrid`: a site that runs without the
 *  grid is not asked for its fault level. */
export function GridConnectionCard({ mode, connectionType, limits, offGrid = false }: {
  mode: ScorecardMode; connectionType?: string | null; limits?: ReactNode; offGrid?: boolean
}) {
  const { data } = useGridReadiness()
  const faults = usePocFaultBuses().map(b => b.value).filter((v): v is number => v != null)
  const fault = faults.length ? `${Number(Math.min(...faults).toPrecision(6))} MVA` : null
  const code = data?.profile.title ?? data?.profile.id ?? null
  return (
    <section data-testid="grid-connection-card" aria-label={CONNECTION_WORDS.card}
      className="flex flex-col gap-1.5 rounded border border-border px-3 py-2">
      <h3 className="text-[12px] font-semibold text-text">{CONNECTION_WORDS.card}</h3>
      <ul className="flex flex-col gap-1">
        {connectionType && <Fact label={CONNECTION_WORDS.connectionType} value={connectionType} testId="gc-card-type" />}
        {limits}
        {fault ? <Fact label={CONNECTION_WORDS.faultLevel} value={fault} testId="gc-card-fault" />
          : offGrid ? <Fact label={CONNECTION_WORDS.faultLevel} value="not needed, off-grid" testId="gc-card-fault" /> : (
          <li data-testid="gc-card-fault" className="text-[12px]">
            <button type="button" onClick={openFaultLevelEditor} className="text-link underline underline-offset-2">
              Missing: {CONNECTION_WORDS.faultLevel} {'\u203A'}
            </button>
          </li>
        )}
        {code && <Fact label={CONNECTION_WORDS.gridCode} value={code} testId="gc-card-code" />}
      </ul>
      {data && (
        <p data-testid="gc-card-verdict" className="text-[12px] text-text">
          {summaryText(data.count, mode)}{' '}
          <OpenScorecardLink testId="gc-card-open-scorecard" />
        </p>
      )}
    </section>
  )
}
