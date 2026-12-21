// Live lookup admin page (SCU 05 L4 PR4c2b; UX (57) plan GO 1–6, GK B (108) K9).
// The org admin turns live lookup on for their own org, picks hosts, lowers
// the daily budget and reads the audit; a super-admin can also suspend it for
// every organization. Every write sends the revision the page read, and a
// 409 live_fetch_settings_moved reloads the settings.
import { useEffect, useMemo, useState, type ReactNode } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { isAxiosError } from 'axios'
import toast from 'react-hot-toast'
import {
  adminApi,
  type LiveFetchAuditRow,
  type LiveFetchHost,
  type LiveFetchState,
  type LiveFetchWriteResult,
} from '../../api/admin'
import { Btn, PageBody, PageHeader, PageSection, Tag } from '../../components/PageKit'
import { ConfirmDialog } from '../../components/ConfirmDialog'
import { runWhen } from '../results/runWhen'
import { MIB, countryName, decisionWords, parseCap, reasonWords } from './liveFetchWords'

export const LIVE_FETCH_QUERY_KEY = ['admin', 'live-fetch'] as const
const AUDIT_QUERY_KEY = ['admin', 'live-fetch', 'audit'] as const
const AUDIT_PAGE = 50

const INPUT = 'w-28 rounded-xl border border-[var(--brand-line)] bg-[var(--brand-surface-2)] px-3 py-1.5 text-sm text-[var(--brand-ink)] outline-none focus:border-[var(--brand-accent)] focus:ring-2 focus:ring-[color-mix(in_srgb,var(--brand-accent)_28%,transparent)]'
const CARD = 'rounded-2xl border border-[var(--brand-line)] bg-[var(--brand-surface-2)] px-4 py-3'
const DIM = 'text-xs text-[var(--brand-ink-dim)]'

function errorOf(err: unknown): { kind?: string; message: string } {
  if (isAxiosError(err)) {
    const detail = err.response?.data?.detail
    if (detail && typeof detail === 'object' && typeof detail.message === 'string') {
      return { kind: typeof detail.error_kind === 'string' ? detail.error_kind : undefined, message: detail.message }
    }
    if (typeof detail === 'string') return { message: detail }
  }
  return { message: 'The request failed. Check your connection and try again.' }
}

/** A switch that can be disabled, with the reason read out beside it. */
function Switch({
  id, on, disabled, label, onChange, describedBy,
}: {
  id: string
  on: boolean
  disabled: boolean
  label: string
  onChange: (next: boolean) => void
  describedBy?: string
}) {
  return (
    <button
      aria-checked={on}
      aria-describedby={describedBy}
      className="inline-flex items-center gap-2.5 rounded-lg py-1.5 text-left disabled:cursor-not-allowed disabled:opacity-60"
      disabled={disabled}
      id={id}
      onClick={() => onChange(!on)}
      role="switch"
      type="button"
    >
      <span className={`relative h-[15px] w-[26px] shrink-0 rounded-full transition-colors ${on ? 'bg-success' : 'bg-border-2'}`}>
        <span className={`absolute left-[1.5px] top-[1.5px] h-3 w-3 rounded-full bg-white shadow-[var(--shadow-sm)] transition-transform ${on ? 'translate-x-[11px]' : ''}`} />
      </span>
      <span className="text-sm font-medium text-[var(--brand-ink)]">{label}</span>
    </button>
  )
}

/** Why the org switch cannot be turned on, and who can change that. Null when it can. */
export function whyOrgSwitchIsLocked(state: LiveFetchState): string | null {
  if (!state.opted_in) {
    return 'This deployment has not opted in to live lookup. Your operator turns it on in the server settings.'
  }
  if (state.suspended) {
    return state.can_suspend
      ? 'Live lookup is suspended for every organization. Resume it below to turn it on.'
      : 'Live lookup is suspended for every organization. A super-admin can resume it.'
  }
  if (!state.audit_key_set) {
    return 'The audit key is not set, so no lookup can be recorded. Your operator sets it in the server settings.'
  }
  return null
}

export default function LiveFetchPage() {
  const queryClient = useQueryClient()
  const state = useQuery({ queryKey: LIVE_FETCH_QUERY_KEY, queryFn: adminApi.getLiveFetch, retry: false })

  const reload = () => {
    void queryClient.invalidateQueries({ queryKey: LIVE_FETCH_QUERY_KEY })
  }

  function onWriteError(err: unknown) {
    const { kind, message } = errorOf(err)
    if (kind === 'live_fetch_settings_moved') {
      toast.error('These settings changed since you opened them. The page now shows the latest; check them and try again.')
      reload()
      return
    }
    toast.error(message)
  }

  function onWriteDone(result: LiveFetchWriteResult, done: string) {
    if (result.audit_failed) {
      toast.error(`${done} The change could not be written to the audit; tell your operator.`)
    } else {
      toast.success(done)
    }
    reload()
  }

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <PageHeader
        eyebrow="Admin / live lookup"
        title="Live lookup"
        subtitle="Let the assistant read tariff pages from a short list of grid-operator sites, for your organization. Every lookup is asked for in a chat, confirmed by the user and recorded below."
      />
      <PageBody>
        {state.isPending ? (
          <div className="rounded-2xl border border-dashed border-[var(--brand-line)] px-5 py-8 text-sm text-[var(--brand-ink-dim)]" role="status">
            Loading live lookup settings…
          </div>
        ) : state.isError ? (
          <div className="flex flex-wrap items-center gap-3 rounded-2xl border border-[var(--brand-line)] px-5 py-6 text-sm text-[var(--brand-ink)]" role="alert">
            <span>Live lookup settings could not be loaded. {errorOf(state.error).message}</span>
            <Btn onClick={() => void state.refetch()} variant="ghost">Retry</Btn>
          </div>
        ) : (
          <LoadedPage onWriteDone={onWriteDone} onWriteError={onWriteError} state={state.data} />
        )}
      </PageBody>
    </div>
  )
}

function LoadedPage({
  state, onWriteDone, onWriteError,
}: {
  state: LiveFetchState
  onWriteDone: (r: LiveFetchWriteResult, done: string) => void
  onWriteError: (err: unknown) => void
}) {
  return (
    <>
      <StatusSection onWriteDone={onWriteDone} onWriteError={onWriteError} state={state} />
      <HostsSection onWriteDone={onWriteDone} onWriteError={onWriteError} state={state} />
      <CapsSection onWriteDone={onWriteDone} onWriteError={onWriteError} state={state} />
      <AuditSection />
    </>
  )
}

function Fact({ label, value, note }: { label: string; value: ReactNode; note?: ReactNode }) {
  return (
    <div className={CARD}>
      <dt className="text-xs font-semibold uppercase tracking-[0.16em] text-[var(--brand-ink-dim)]">{label}</dt>
      <dd className="mt-1 text-sm text-[var(--brand-ink)]">{value}</dd>
      {note ? <dd className={`mt-1 ${DIM}`}>{note}</dd> : null}
    </div>
  )
}

type SectionProps = {
  state: LiveFetchState
  onWriteDone: (r: LiveFetchWriteResult, done: string) => void
  onWriteError: (err: unknown) => void
}

function StatusSection({ state, onWriteDone, onWriteError }: SectionProps) {
  const [confirmSuspend, setConfirmSuspend] = useState(false)
  const orgs = useQuery({
    queryKey: ['admin', 'organizations'],
    queryFn: adminApi.listOrganizations,
    enabled: state.can_suspend && confirmSuspend,
  })

  const setEnabled = useMutation({
    mutationFn: adminApi.setLiveFetchEnabled,
    onSuccess: (r, on) => onWriteDone(r, on ? 'Live lookup is on for your organization.' : 'Live lookup is off for your organization.'),
    onError: onWriteError,
  })
  const setSuspended = useMutation({
    mutationFn: adminApi.setLiveFetchSuspended,
    onSuccess: (r, on) => {
      setConfirmSuspend(false)
      onWriteDone(r, on ? 'Live lookup is suspended for every organization.' : 'Live lookup is resumed.')
    },
    onError: err => {
      setConfirmSuspend(false)
      onWriteError(err)
    },
  })

  // Turning off is always allowed; turning on needs the deployment's say-so.
  const locked = whyOrgSwitchIsLocked(state)
  const orgSwitchDisabled = setEnabled.isPending || (!state.org_enabled && locked !== null)
  const orgNames = (orgs.data ?? []).map(o => o.name).sort((a, b) => a.localeCompare(b))

  return (
    <PageSection title="Status">
      <dl className="grid gap-3 md:grid-cols-3">
        <Fact
          label="Deployment"
          note={state.opted_in ? 'Your operator has opted this deployment in.' : 'Only your operator can opt the deployment in.'}
          value={<Tag tone={state.opted_in ? 'ok' : 'warn'}>{state.opted_in ? 'Opted in' : 'Not opted in'}</Tag>}
        />
        <Fact
          label="Audit key"
          note={state.audit_key_set ? 'Lookups are recorded with it.' : 'Live lookup stays off until your operator sets it.'}
          value={<Tag tone={state.audit_key_set ? 'ok' : 'warn'}>{state.audit_key_set ? 'Set' : 'Not set'}</Tag>}
        />
        <Fact
          label="Every organization"
          note={state.suspended ? 'A super-admin suspended live lookup for every organization.' : 'Not suspended.'}
          value={<Tag tone={state.suspended ? 'err' : 'ok'}>{state.suspended ? 'Suspended' : 'Running'}</Tag>}
        />
      </dl>

      <div className={`mt-3 ${CARD}`}>
        <Switch
          describedBy="live-fetch-org-why"
          disabled={orgSwitchDisabled}
          id="live-fetch-org"
          label="Live lookup for your organization"
          on={state.org_enabled}
          onChange={next => setEnabled.mutate(next)}
        />
        <p className={`mt-1 ${DIM}`} id="live-fetch-org-why">
          {!state.org_enabled && locked
            ? locked
            : state.org_enabled && locked
              ? `It is on for your organization, but no lookup runs: ${locked.charAt(0).toLowerCase()}${locked.slice(1)}`
              : state.org_enabled
                ? 'Users in your organization can ask the assistant to look up a tariff page.'
                : 'Off. You, as an org admin, can turn it on.'}
        </p>
      </div>

      {state.can_suspend ? (
        <div className={`mt-3 ${CARD}`}>
          <Switch
            describedBy="live-fetch-suspend-why"
            disabled={setSuspended.isPending}
            id="live-fetch-suspend"
            label="Suspend live lookup for every organization"
            on={state.suspended}
            onChange={next => (next ? setConfirmSuspend(true) : setSuspended.mutate(false))}
          />
          <p className={`mt-1 ${DIM}`} id="live-fetch-suspend-why">
            Super-admin only. Stops every lookup at once, whatever each organization has chosen.
          </p>
        </div>
      ) : null}

      <ConfirmDialog
        confirmLabel="Suspend for every organization"
        danger
        message={
          <div className="space-y-2">
            <p>Live lookup stops at once for every organization in this deployment:</p>
            {orgs.isPending ? (
              <p>Loading organizations…</p>
            ) : orgs.isError ? (
              <p>The organization list could not be loaded; the suspension still applies to all of them.</p>
            ) : (
              <ul className="max-h-40 list-disc overflow-auto pl-5">
                {orgNames.map(name => <li key={name}>{name}</li>)}
              </ul>
            )}
            <p>Each organization keeps its own setting and gets it back when you resume.</p>
          </div>
        }
        onCancel={() => setConfirmSuspend(false)}
        onConfirm={() => setSuspended.mutate(true)}
        open={confirmSuspend}
        pending={setSuspended.isPending}
        title="Suspend live lookup?"
      />
    </PageSection>
  )
}

function HostsSection({ state, onWriteDone, onWriteError }: SectionProps) {
  const saved = useMemo(() => new Set(state.hosts.filter(h => h.selected).map(h => h.id)), [state.hosts])
  const [picked, setPicked] = useState<Set<string>>(saved)
  useEffect(() => setPicked(saved), [saved, state.hosts_revision])

  const groups = useMemo(() => {
    const byCountry = new Map<string, LiveFetchHost[]>()
    for (const h of state.hosts) {
      const name = countryName(h.country)
      byCountry.set(name, [...(byCountry.get(name) ?? []), h])
    }
    return [...byCountry.entries()].sort(([a], [b]) => a.localeCompare(b))
  }, [state.hosts])

  const save = useMutation({
    mutationFn: () => adminApi.saveLiveFetchHosts([...picked].sort(), state.hosts_revision),
    onSuccess: r => onWriteDone(r, 'Hosts saved.'),
    onError: onWriteError,
  })

  const stale = state.stale_host_ids
  const dirty = stale.length > 0 || picked.size !== saved.size || [...picked].some(id => !saved.has(id))

  function toggle(id: string) {
    setPicked(prev => {
      const next = new Set(prev)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })
  }

  return (
    <PageSection
      count={`${picked.size} of ${state.hosts.length}`}
      hint="The assistant may read only the hosts ticked here. The list itself ships with the app."
      title="Hosts"
    >
      {state.hosts.length === 0 ? (
        <p className={DIM}>The shipped list has no hosts.</p>
      ) : (
        <div className="grid gap-3 md:grid-cols-2">
          {groups.map(([country, hosts]) => (
            <fieldset className={CARD} key={country}>
              <legend className="px-1 text-xs font-semibold uppercase tracking-[0.16em] text-[var(--brand-ink-dim)]">{country}</legend>
              {hosts.map(h => (
                <label className="flex items-baseline gap-2 py-1 text-sm text-[var(--brand-ink)]" key={h.id}>
                  <input checked={picked.has(h.id)} onChange={() => toggle(h.id)} type="checkbox" />
                  <span className="font-medium">{h.host}</span>
                  <span className={DIM}>{h.operator}</span>
                </label>
              ))}
            </fieldset>
          ))}
        </div>
      )}
      {stale.length > 0 ? (
        <fieldset className={`mt-3 ${CARD}`} disabled>
          <legend className="px-1 text-xs font-semibold uppercase tracking-[0.16em] text-[var(--brand-ink-dim)]">No longer on the shipped list</legend>
          {stale.map(id => (
            <label className="flex items-baseline gap-2 py-1 text-sm text-[var(--brand-ink-dim)]" key={id}>
              <input checked disabled readOnly type="checkbox" />
              <span className="font-medium">{id}</span>
              <span>Not offered any more; never looked up. Saving your hosts removes it.</span>
            </label>
          ))}
        </fieldset>
      ) : null}
      <div className="mt-3 flex items-center gap-3">
        <Btn disabled={!dirty || save.isPending} onClick={() => save.mutate()} variant="primary">
          {save.isPending ? 'Saving…' : 'Save hosts'}
        </Btn>
        {dirty && !save.isPending ? <span className={DIM}>Unsaved changes.</span> : null}
      </div>
    </PageSection>
  )
}

function mibText(bytes: number | null): string {
  return bytes == null ? '' : String(Math.floor(bytes / MIB))
}

function CapsSection({ state, onWriteDone, onWriteError }: SectionProps) {
  const { caps } = state
  const ceilingMib = Math.floor(caps.deployment_bytes / MIB)
  const [requests, setRequests] = useState(caps.max_requests == null ? '' : String(caps.max_requests))
  const [mib, setMib] = useState(mibText(caps.max_bytes))
  useEffect(() => {
    setRequests(caps.max_requests == null ? '' : String(caps.max_requests))
    setMib(mibText(caps.max_bytes))
  }, [caps.max_requests, caps.max_bytes, state.caps_revision])

  const req = parseCap(requests, caps.deployment_requests, 'requests')
  const size = parseCap(mib, ceilingMib, 'MiB')
  // An untouched byte cap goes back as stored, not rounded to whole MiB.
  const bytes = mib === mibText(caps.max_bytes)
    ? caps.max_bytes
    : 'value' in size && size.value != null ? size.value * MIB : null
  const valid = 'value' in req && 'value' in size
  const dirty = requests !== (caps.max_requests == null ? '' : String(caps.max_requests)) || mib !== mibText(caps.max_bytes)

  const save = useMutation({
    mutationFn: () => adminApi.saveLiveFetchCaps('value' in req ? req.value : null, bytes, state.caps_revision),
    onSuccess: r => onWriteDone(r, 'Daily budget saved.'),
    onError: onWriteError,
  })

  return (
    <PageSection
      hint="Your organization's budget over any 24 hours. Leave a box empty to use the deployment's ceiling; you can only lower it."
      title="Daily budget"
    >
      <div className="grid gap-3 md:grid-cols-2">
        <CapField
          ceiling={`Deployment ceiling: ${caps.deployment_requests.toLocaleString('en-GB')} requests`}
          error={'error' in req ? req.error : null}
          id="live-fetch-cap-requests"
          label="Requests"
          onChange={setRequests}
          value={requests}
        />
        <CapField
          ceiling={`Deployment ceiling: ${ceilingMib.toLocaleString('en-GB')} MiB`}
          error={'error' in size ? size.error : null}
          id="live-fetch-cap-bytes"
          label="Data read (MiB)"
          onChange={setMib}
          value={mib}
        />
      </div>
      <div className="mt-3">
        <Btn disabled={!dirty || !valid || save.isPending} onClick={() => save.mutate()} variant="primary">
          {save.isPending ? 'Saving…' : 'Save budget'}
        </Btn>
      </div>
    </PageSection>
  )
}

function CapField({
  id, label, value, onChange, ceiling, error,
}: {
  id: string
  label: string
  value: string
  onChange: (v: string) => void
  ceiling: string
  error: string | null
}) {
  return (
    <div className={CARD}>
      <label className="text-xs font-semibold uppercase tracking-[0.16em] text-[var(--brand-ink-dim)]" htmlFor={id}>{label}</label>
      <div className="mt-1 flex flex-wrap items-center gap-3">
        <input
          aria-describedby={`${id}-ceiling${error ? ` ${id}-error` : ''}`}
          aria-invalid={error ? true : undefined}
          className={INPUT}
          id={id}
          inputMode="numeric"
          onChange={e => onChange(e.target.value)}
          placeholder="Deployment's"
          value={value}
        />
        <span className={DIM} id={`${id}-ceiling`}>{ceiling}</span>
      </div>
      {error ? <p className="mt-1 text-xs text-danger" id={`${id}-error`} role="alert">{error}</p> : null}
    </div>
  )
}

function AuditSection() {
  const [pages, setPages] = useState<LiveFetchAuditRow[][]>([])
  const first = useQuery({
    queryKey: AUDIT_QUERY_KEY,
    queryFn: () => adminApi.getLiveFetchAudit(undefined, AUDIT_PAGE),
    retry: false,
  })
  useEffect(() => setPages([]), [first.data])
  const more = useMutation({
    mutationFn: (last: LiveFetchAuditRow) => adminApi.getLiveFetchAudit({ before: last.created_at, before_id: last.id }, AUDIT_PAGE),
    onSuccess: page => setPages(prev => [...prev, page.rows]),
    onError: err => toast.error(`Older entries could not be loaded. ${errorOf(err).message}`),
  })

  const rows = [...(first.data?.rows ?? []), ...pages.flat()]
  const lastPage = pages.length ? pages[pages.length - 1] : first.data?.rows ?? []
  const hasMore = lastPage.length === AUDIT_PAGE

  return (
    <PageSection hint="Newest first. Your organization's lookups and setting changes." title="Audit">
      {first.isPending ? (
        <p className={DIM} role="status">Loading the audit…</p>
      ) : first.isError ? (
        <div className="flex flex-wrap items-center gap-3 text-sm text-[var(--brand-ink)]" role="alert">
          <span>The audit could not be loaded. {errorOf(first.error).message}</span>
          <Btn onClick={() => void first.refetch()} variant="ghost">Retry</Btn>
        </div>
      ) : rows.length === 0 ? (
        <p className={DIM}>No live lookups yet.</p>
      ) : (
        <>
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm text-[var(--brand-ink)]">
              <thead className={DIM}>
                <tr>
                  <th className="py-1.5 pr-3 font-semibold">When</th>
                  <th className="py-1.5 pr-3 font-semibold">Decision</th>
                  <th className="py-1.5 pr-3 font-semibold">Reason</th>
                  <th className="py-1.5 pr-3 font-semibold">Host</th>
                  <th className="py-1.5 font-semibold">Detail</th>
                </tr>
              </thead>
              <tbody>
                {rows.map(r => (
                  <tr className="border-t border-[var(--brand-line)] align-top" key={r.id}>
                    <td className="whitespace-nowrap py-1.5 pr-3">{runWhen(r.created_at) ?? '—'}</td>
                    <td className="py-1.5 pr-3">{decisionWords(r.decision)}</td>
                    <td className="py-1.5 pr-3">{reasonWords(r.decision === 'changed' ? r.switch_key ?? r.reason : r.reason)}</td>
                    <td className="whitespace-nowrap py-1.5 pr-3">{r.host ?? '—'}</td>
                    <td className={`py-1.5 ${DIM}`}>{r.detail ?? ''}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {hasMore ? (
            <div className="mt-3">
              <Btn disabled={more.isPending} onClick={() => more.mutate(rows[rows.length - 1])} variant="ghost">
                {more.isPending ? 'Loading…' : 'Show older entries'}
              </Btn>
            </div>
          ) : null}
        </>
      )}
    </PageSection>
  )
}
