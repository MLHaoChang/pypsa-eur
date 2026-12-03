import { hasWarning, WARNED_LABEL, warningText, type AnswerReceipt } from '../utils/answerAssurance'
import { readableProfile, readableWindow } from '../utils/readableTime'
import type { NavigationEntry } from '../utils/answerAssurance'
import { approvedChatHref } from '../utils/chatLinks'
import { CardMeta } from './CardMeta'
import { unitLabel } from '../utils/assetForm'

// What the Load flow tab shows instead of the checked solve and window (S3b).
const VIEW_REASON: Record<NonNullable<NavigationEntry['reason']>, string> = {
  window_differs: 'a different time window',
  source_not_lopf: "results other than the optimisation's",
  inputs_changed: 'inputs changed since the checked run',
  fingerprint_basis_unknown: "a solve that can't be matched to the checked one",
  project_differs: 'another project',
}

/** The Load flow line: "showing" only with a confirmed, matching display. */
export function loadflowLine(entry: NavigationEntry): string | null {
  if (entry.shows === 'checked_evidence' && entry.window) {
    return `Load flow is showing the solve and window that were checked (${readableWindow(entry.window.start, entry.window.end)}).`
  }
  if (entry.shows === 'different_view' && entry.reason) {
    // Unknown basis: a mismatch is not known, so no "different" claim and "may not be".
    if (entry.reason === 'fingerprint_basis_unknown') {
      return `Load flow opened. It shows ${VIEW_REASON[entry.reason]}, so the numbers there may not be the checked ones.`
    }
    return `Load flow was opened on a different window or solve than the one checked. It shows ${VIEW_REASON[entry.reason]}, so the numbers there are not the checked ones.`
  }
  return entry.shows === 'not_confirmed' ? 'Load flow opened.' : null
}

export function CheckedEvidenceCard({ answerId, receipt, sourceLabel }: { answerId: string; receipt: AnswerReceipt; sourceLabel?: string }) {
  const scope = receipt.request_scope
  const clarifying = receipt.result_slots?.some(s => s.disposition === 'needs_clarification') === true
  // AA-13: a warning slot (policy "5") marks an interval the values leave out.
  const warned = hasWarning(receipt)
  // The backend lists each warning slot again as a "<metric>: <reason>" limitation;
  // the warning row already words it, so that raw line is not shown (UX 3, #1831).
  const warningPrefixes = (receipt.result_slots ?? []).filter(s => s.disposition === 'warning').map(s => `${s.metric}: `)
  const limitations = receipt.limitations.filter(text => !warningPrefixes.some(prefix => text.startsWith(prefix)))
  const exportHref = approvedChatHref(`/api/chat/answers/${encodeURIComponent(answerId)}/export?format=zip`, ['export'])
  return <details className="mt-2 text-[11px] border border-border rounded p-2" data-testid="checked-evidence-card">
    <summary className="cursor-pointer">{clarifying ? 'Clarification needed' : warned ? WARNED_LABEL : receipt.request_complete === true ? 'Requested results checked' : 'Checked evidence and limitations'}</summary>
    <div className="mt-2 space-y-1">
      <CardMeta entries={[
        ['assurance', clarifying ? 'Nothing checked yet' : 'Checked against evidence'],
        ['source', scope
          ? [sourceLabel ?? (scope.retain ? 'Retained run' : 'Current run'), scope.entity_id, readableProfile(scope.profile)].filter(Boolean).join(' · ')
          : sourceLabel],
        ['time', scope?.start ? readableWindow(scope.start, scope.end) : null],
        ['units', scope?.cost_basis ? unitLabel(scope.cost_basis.currency) : null],
      ]} />
      {receipt.navigation?.map(n => loadflowLine(n)).filter(Boolean).map((line, i) =>
        <p key={i} data-testid="checked-loadflow-view">{line}</p>)}
      {scope?.cost_basis && <p>Cost basis: {scope.cost_basis.currency}, price year {scope.cost_basis.price_year},
        {' '}annual fixed cost fraction {scope.cost_basis.annual_fixed_cost_fraction}</p>}
      {receipt.result_slots && <ul>{receipt.result_slots.map(s => s.disposition === 'warning'
        ? <li key={s.metric} className="text-warn" data-testid="checked-warning-slot">{warningText(s)}</li>
        : <li key={s.metric}>
        {s.metric.replace(/_/g, ' ')}: {s.disposition === 'answered' ? 'checked and answered' : s.disposition.replace(/_/g, ' ')}
        {s.valid_snapshots !== undefined && ` (${s.valid_snapshots}/${s.requested_snapshots} snapshots)`}
        {s.reason && ` — ${s.reason.replace(/_/g, ' ')}`}
      </li>)}</ul>}
      {limitations.length > 0 && <ul aria-label="Answer limitations">{limitations.map((text, i) => <li key={i}>{`Limitation: ${text}`}</li>)}</ul>}
      {clarifying ? <p>No result has been checked. Answer the clarification to continue.</p>
        : <p>{receipt.checked_block_ids.length === 1 ? '1 fact' : `${receipt.checked_block_ids.length} facts`} checked against evidence. This does not certify the engineering model. The answer rounds its figures. The download below has the exact values.</p>}
      {receipt.reviewer_status !== 'not_required' && <p>Interpretation review: {receipt.reviewer_status.replace(/_/g, ' ')}</p>}
      <div className="flex flex-wrap gap-2">
        {!clarifying && exportHref && <a className="underline" href={exportHref} download>Download checked values and evidence</a>}
        {receipt.evidence_ids.map((id, i) => {
          const href = approvedChatHref(`/api/chat/evidence/${encodeURIComponent(id)}`, ['evidence'])
          return href && <a key={id} className="underline" href={href} target="_blank" rel="noopener noreferrer">Evidence {i + 1}</a>
        })}
      </div>
    </div>
  </details>
}
