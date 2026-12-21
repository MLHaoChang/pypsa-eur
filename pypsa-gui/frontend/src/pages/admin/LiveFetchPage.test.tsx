// SCU 05 L4 PR4c2b: the Live lookup admin page (UX (57) plan GO 1–6,
// GK B (108) K9). Each test names the point it holds.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { AxiosError, AxiosHeaders } from 'axios'
import toast from 'react-hot-toast'

import { adminApi, type LiveFetchState } from '../../api/admin'
import LiveFetchPage from './LiveFetchPage'
import { readdirSync, readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { DECISIONS, REASONS, auditWhen, countryName, decisionWords, parseCap, reasonWords } from './liveFetchWords'

vi.mock('react-hot-toast', () => ({ default: { success: vi.fn(), error: vi.fn() } }))
vi.mock('../../api/admin', () => ({
  adminApi: {
    getLiveFetch: vi.fn(),
    setLiveFetchEnabled: vi.fn(),
    setLiveFetchSuspended: vi.fn(),
    saveLiveFetchHosts: vi.fn(),
    saveLiveFetchCaps: vi.fn(),
    getLiveFetchAudit: vi.fn(),
    listOrganizations: vi.fn(),
  },
}))

const MIB = 1024 * 1024

function makeState(over: Partial<LiveFetchState> = {}): LiveFetchState {
  return {
    opted_in: true,
    audit_key_set: true,
    suspended: false,
    org_enabled: false,
    allowlist_version: 'v1',
    hosts: [
      { id: 'de-a', host: 'netz-a.example.de', country: 'DE', operator: 'Netz A GmbH', selected: true },
      { id: 'at-b', host: 'netz-b.example.at', country: 'AT', operator: 'Netz B AG', selected: false },
    ],
    stale_host_ids: [],
    hosts_revision: 'hrev-1',
    caps: { max_requests: null, max_bytes: null, deployment_requests: 200, deployment_bytes: 250 * MIB },
    caps_revision: 'crev-1',
    can_suspend: false,
    ...over,
  }
}

function refusal(status: number, kind: string, message: string) {
  const headers = new AxiosHeaders()
  return new AxiosError('refused', String(status), { headers }, null, {
    status, statusText: '', headers: {}, config: { headers }, data: { detail: { error_kind: kind, message } },
  })
}

// No jest-dom in this repo: read the DOM directly.
function described(el: HTMLElement): string {
  return (el.getAttribute('aria-describedby') ?? '').split(' ').filter(Boolean)
    .map(id => document.getElementById(id)?.textContent ?? '').join(' ')
}
const disabled = (el: HTMLElement) => (el as HTMLButtonElement | HTMLInputElement).disabled

function renderPage() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <LiveFetchPage />
    </QueryClientProvider>,
  )
}

beforeEach(() => {
  vi.mocked(adminApi.getLiveFetchAudit).mockResolvedValue({ rows: [] })
  vi.mocked(adminApi.listOrganizations).mockResolvedValue([
    { id: 'o2', name: 'Zeta Energy' },
    { id: 'o1', name: 'Alpha Power' },
  ])
  for (const fn of [adminApi.setLiveFetchEnabled, adminApi.setLiveFetchSuspended, adminApi.saveLiveFetchHosts, adminApi.saveLiveFetchCaps]) {
    vi.mocked(fn).mockResolvedValue({ ok: true, audit_failed: false })
  }
})

afterEach(() => {
  cleanup()
  vi.clearAllMocks()
})

describe('loading and errors (K9)', () => {
  it('shows a loading state and no host selection while loading', () => {
    vi.mocked(adminApi.getLiveFetch).mockReturnValue(new Promise(() => {}))
    renderPage()
    expect(screen.getByRole('status').textContent).toContain('Loading live lookup settings')
    expect(screen.queryByRole('checkbox')).toBeNull()
    expect(screen.queryByRole('switch')).toBeNull()
  })

  it('shows the error with a retry that reloads', async () => {
    vi.mocked(adminApi.getLiveFetch)
      .mockRejectedValueOnce(refusal(403, 'live_fetch_admin_only', 'Only an org admin can change live lookup.'))
      .mockResolvedValueOnce(makeState())
    renderPage()
    const alert = await screen.findByRole('alert')
    expect(alert.textContent).toContain('Only an org admin can change live lookup.')
    await userEvent.click(within(alert).getByRole('button', { name: 'Retry' }))
    expect(await screen.findByRole('switch', { name: 'Live lookup for your organization' })).toBeTruthy()
    expect(adminApi.getLiveFetch).toHaveBeenCalledTimes(2)
  })

  it('reloads the settings on 409 live_fetch_settings_moved', async () => {
    vi.mocked(adminApi.getLiveFetch).mockResolvedValue(makeState())
    vi.mocked(adminApi.saveLiveFetchHosts).mockRejectedValueOnce(
      refusal(409, 'live_fetch_settings_moved', 'These settings changed since you opened them. Reload and try again.'),
    )
    renderPage()
    await userEvent.click(await screen.findByRole('checkbox', { name: /netz-b\.example\.at/ }))
    await userEvent.click(screen.getByRole('button', { name: 'Save hosts' }))
    await waitFor(() => expect(adminApi.getLiveFetch).toHaveBeenCalledTimes(2))
    expect(toast.error).toHaveBeenCalledWith(expect.stringContaining('The page now shows the latest'))
  })
})

describe('switches (UX 1–3, K9)', () => {
  it('names the feature "Live lookup" and shows the audit key only as set or not set', async () => {
    vi.mocked(adminApi.getLiveFetch).mockResolvedValue(makeState({ audit_key_set: false }))
    renderPage()
    expect(await screen.findByRole('heading', { name: 'Live lookup' })).toBeTruthy()
    expect(await screen.findByText('Not set')).toBeTruthy()
    expect(screen.queryByText(/PYPSA_GUI_LIVE_FETCH_AUDIT_KEY/)).toBeNull()
  })

  it('disables the org switch when the deployment is not opted in, and says who can change it', async () => {
    vi.mocked(adminApi.getLiveFetch).mockResolvedValue(makeState({ opted_in: false }))
    renderPage()
    const sw = await screen.findByRole('switch', { name: 'Live lookup for your organization' })
    expect(disabled(sw)).toBe(true)
    expect(described(sw)).toMatch(/not opted in.*operator/i)
  })

  it('disables the org switch while suspended, naming a super-admin', async () => {
    vi.mocked(adminApi.getLiveFetch).mockResolvedValue(makeState({ suspended: true }))
    renderPage()
    const sw = await screen.findByRole('switch', { name: 'Live lookup for your organization' })
    expect(disabled(sw)).toBe(true)
    expect(described(sw)).toMatch(/suspended.*super-admin can resume/i)
  })

  it('always lets an admin switch it off', async () => {
    vi.mocked(adminApi.getLiveFetch).mockResolvedValue(makeState({ org_enabled: true, suspended: true }))
    renderPage()
    const sw = await screen.findByRole('switch', { name: 'Live lookup for your organization' })
    expect(disabled(sw)).toBe(false)
    await userEvent.click(sw)
    expect(vi.mocked(adminApi.setLiveFetchEnabled).mock.calls[0][0]).toBe(false)
  })

  it('turns it on when nothing holds it off', async () => {
    vi.mocked(adminApi.getLiveFetch).mockResolvedValue(makeState())
    renderPage()
    await userEvent.click(await screen.findByRole('switch', { name: 'Live lookup for your organization' }))
    expect(vi.mocked(adminApi.setLiveFetchEnabled).mock.calls[0][0]).toBe(true)
    await waitFor(() => expect(toast.success).toHaveBeenCalledWith('Live lookup is on for your organization.'))
  })

  it('says so when a switch-off commits without its audit row', async () => {
    vi.mocked(adminApi.getLiveFetch).mockResolvedValue(makeState({ org_enabled: true }))
    vi.mocked(adminApi.setLiveFetchEnabled).mockResolvedValueOnce({ ok: true, audit_failed: true })
    renderPage()
    await userEvent.click(await screen.findByRole('switch', { name: 'Live lookup for your organization' }))
    await waitFor(() => expect(toast.error).toHaveBeenCalledWith(expect.stringContaining('could not be written to the audit')))
  })

  it('shows the suspend switch only when can_suspend', async () => {
    vi.mocked(adminApi.getLiveFetch).mockResolvedValue(makeState())
    renderPage()
    await screen.findByRole('switch', { name: 'Live lookup for your organization' })
    expect(screen.queryByRole('switch', { name: /Suspend/ })).toBeNull()
  })

  it('confirms a suspend naming every org before sending it', async () => {
    vi.mocked(adminApi.getLiveFetch).mockResolvedValue(makeState({ can_suspend: true }))
    renderPage()
    await userEvent.click(await screen.findByRole('switch', { name: 'Suspend live lookup for every organization' }))
    expect(adminApi.setLiveFetchSuspended).not.toHaveBeenCalled()
    const dialog = await screen.findByRole('dialog')
    const names = (await within(dialog).findAllByRole('listitem')).map(li => li.textContent)
    expect(names).toEqual(['Alpha Power', 'Zeta Energy'])
    await userEvent.click(within(dialog).getByRole('button', { name: 'Suspend for every organization' }))
    expect(vi.mocked(adminApi.setLiveFetchSuspended).mock.calls[0][0]).toBe(true)
  })
})

describe('hosts (UX 4, K9)', () => {
  it('groups hosts by country name, host name with its operator, and saves with the revision', async () => {
    vi.mocked(adminApi.getLiveFetch).mockResolvedValue(makeState())
    renderPage()
    const austria = (await screen.findByText('Austria')).closest('fieldset')!
    expect(within(austria).getByText('netz-b.example.at')).toBeTruthy()
    expect(within(austria).getByText('Netz B AG')).toBeTruthy()
    expect(screen.getByText('Germany')).toBeTruthy()
    expect(disabled(screen.getByRole('button', { name: 'Save hosts' }))).toBe(true)
    expect(screen.getAllByText('No changes to save.').length).toBe(2)
    await userEvent.click(within(austria).getByRole('checkbox'))
    await userEvent.click(screen.getByRole('button', { name: 'Save hosts' }))
    expect(vi.mocked(adminApi.saveLiveFetchHosts).mock.calls[0]).toEqual([['at-b', 'de-a'], 'hrev-1'])
  })

  it('shows stale host ids disabled and labelled, and saving drops them', async () => {
    vi.mocked(adminApi.getLiveFetch).mockResolvedValue(makeState({ stale_host_ids: ['gone-1'] }))
    renderPage()
    const stale = (await screen.findByText('No longer on the shipped list')).closest('fieldset')!
    const box = within(stale).getByRole('checkbox')
    expect(disabled(box)).toBe(true)
    expect((box as HTMLInputElement).checked).toBe(true)
    expect(within(stale).getByText(/No longer offered, so the assistant will not read it/)).toBeTruthy()
    await userEvent.click(screen.getByRole('button', { name: 'Save hosts' }))
    expect(vi.mocked(adminApi.saveLiveFetchHosts).mock.calls[0]).toEqual([['de-a'], 'hrev-1'])
  })
})

describe('revisions after a 409 (GK B (110))', () => {
  const moved = () => refusal(409, 'live_fetch_settings_moved', 'These settings changed since you opened them. Reload and try again.')

  it('hosts: the save after a reload sends the reloaded revision', async () => {
    vi.mocked(adminApi.getLiveFetch)
      .mockResolvedValueOnce(makeState())
      .mockResolvedValue(makeState({ hosts_revision: 'hrev-2' }))
    vi.mocked(adminApi.saveLiveFetchHosts).mockRejectedValueOnce(moved())
    renderPage()
    await userEvent.click(await screen.findByRole('checkbox', { name: /netz-b\.example\.at/ }))
    await userEvent.click(screen.getByRole('button', { name: 'Save hosts' }))
    await waitFor(() => expect(adminApi.getLiveFetch).toHaveBeenCalledTimes(2))
    await waitFor(() => expect(disabled(screen.getByRole('button', { name: 'Save hosts' }))).toBe(true))
    await userEvent.click(screen.getByRole('checkbox', { name: /netz-b\.example\.at/ }))
    await userEvent.click(screen.getByRole('button', { name: 'Save hosts' }))
    expect(vi.mocked(adminApi.saveLiveFetchHosts).mock.calls.map(c => c[1])).toEqual(['hrev-1', 'hrev-2'])
  })

  it('caps: the save after a reload sends the reloaded revision', async () => {
    vi.mocked(adminApi.getLiveFetch)
      .mockResolvedValueOnce(makeState())
      .mockResolvedValue(makeState({ caps_revision: 'crev-2' }))
    vi.mocked(adminApi.saveLiveFetchCaps).mockRejectedValueOnce(moved())
    renderPage()
    const requests = await screen.findByRole('textbox', { name: 'Requests' })
    await userEvent.type(requests, '50')
    await userEvent.click(screen.getByRole('button', { name: 'Save budget' }))
    await waitFor(() => expect(adminApi.getLiveFetch).toHaveBeenCalledTimes(2))
    await waitFor(() => expect((screen.getByRole('textbox', { name: 'Requests' }) as HTMLInputElement).value).toBe(''))
    await userEvent.type(screen.getByRole('textbox', { name: 'Requests' }), '40')
    await userEvent.click(screen.getByRole('button', { name: 'Save budget' }))
    expect(vi.mocked(adminApi.saveLiveFetchCaps).mock.calls.map(c => c[2])).toEqual(['crev-1', 'crev-2'])
  })
})

describe('caps (UX 5)', () => {
  it('shows the deployment ceiling beside each input', async () => {
    vi.mocked(adminApi.getLiveFetch).mockResolvedValue(makeState())
    renderPage()
    expect(described(await screen.findByRole('textbox', { name: 'Requests' }))).toBe('Deployment ceiling: 200 requests')
    expect(described(screen.getByRole('textbox', { name: 'Data read' }))).toBe('Deployment ceiling: 250 MiB')
  })

  it('refuses a cap above the ceiling with a whole sentence, then saves a valid one with the revision', async () => {
    vi.mocked(adminApi.getLiveFetch).mockResolvedValue(makeState())
    renderPage()
    const requests = await screen.findByRole('textbox', { name: 'Requests' })
    await userEvent.type(requests, '500')
    expect(screen.getByRole('alert').textContent).toContain(
      "This is above the deployment's ceiling of 200 requests. Enter 200 or less.",
    )
    expect(disabled(screen.getByRole('button', { name: 'Save budget' }))).toBe(true)
    await userEvent.clear(requests)
    await userEvent.type(requests, '50')
    await userEvent.type(screen.getByRole('textbox', { name: 'Data read' }), '10')
    await userEvent.click(screen.getByRole('button', { name: 'Save budget' }))
    expect(vi.mocked(adminApi.saveLiveFetchCaps).mock.calls[0]).toEqual([50, 10 * MIB, 'crev-1'])
  })

  it('sends an untouched byte cap back as stored', async () => {
    vi.mocked(adminApi.getLiveFetch).mockResolvedValue(makeState({
      caps: { max_requests: 20, max_bytes: 5 * MIB + 7, deployment_requests: 200, deployment_bytes: 250 * MIB },
    }))
    renderPage()
    const requests = await screen.findByRole('textbox', { name: 'Requests' })
    await userEvent.clear(requests)
    await userEvent.type(requests, '30')
    await userEvent.click(screen.getByRole('button', { name: 'Save budget' }))
    expect(vi.mocked(adminApi.saveLiveFetchCaps).mock.calls[0]).toEqual([30, 5 * MIB + 7, 'crev-1'])
  })
})

describe('audit (UX 6)', () => {
  it('says "No live lookups yet." when empty', async () => {
    vi.mocked(adminApi.getLiveFetch).mockResolvedValue(makeState())
    renderPage()
    expect(await screen.findByText('No live lookups yet.')).toBeTruthy()
  })

  it('shows decision and reason in words, and pages with before and before_id', async () => {
    vi.mocked(adminApi.getLiveFetch).mockResolvedValue(makeState())
    const rows = Array.from({ length: 50 }, (_, i) => ({
      id: `id-${i}`, created_at: '2026-10-31T14:05:00+00:00', user_id: null, host: 'netz-a.example.de',
      template_id: null, hop: 0, decision: 'refused', reason: 'live_fetch_timeout', switch_key: null,
      status: null, bytes_read: null, detail: null, allowlist_version: 'v1',
    }))
    vi.mocked(adminApi.getLiveFetchAudit)
      .mockResolvedValueOnce({ rows })
      .mockResolvedValueOnce({ rows: [] })
    renderPage()
    expect((await screen.findAllByText('Refused')).length).toBe(50)
    expect(screen.getAllByText('Timed out').length).toBe(50)
    await userEvent.click(screen.getByRole('button', { name: 'Show older entries' }))
    expect(vi.mocked(adminApi.getLiveFetchAudit).mock.calls[1][0]).toEqual({ before: '2026-10-31T14:05:00+00:00', before_id: 'id-49' })
    await waitFor(() => expect(screen.queryByRole('button', { name: 'Show older entries' })).toBeNull())
  })
})

describe('words', () => {
  it('turns codes into words, keeping an unknown code findable', () => {
    expect(decisionWords('changed')).toBe('Setting changed')
    expect(decisionWords('weird')).toBe('Other')
    expect(reasonWords('org_hosts')).toBe('Hosts')
    expect(reasonWords('live_fetch_new_thing')).toBe('Other (live_fetch_new_thing)')
    expect(reasonWords(null)).toBe('')
    expect(countryName('de')).toBe('Germany')
  })

  it('parses a cap', () => {
    expect(parseCap('', 200, 'requests')).toEqual({ value: null })
    expect(parseCap(' 12 ', 200, 'requests')).toEqual({ value: 12 })
    expect(parseCap('200', 200, 'requests')).toEqual({ value: 200 })
    expect(parseCap('0', 200, 'requests')).toHaveProperty('error', expect.stringMatching(/^Enter a whole number .*\.$/))
    expect(parseCap('1.5', 200, 'requests')).toHaveProperty('error')
    expect(parseCap('201', 200, 'requests')).toHaveProperty('error', expect.stringMatching(/ceiling of 200 requests/))
  })
})

describe('code parity (UX (58) ask 6)', () => {
  const lib = resolve(__dirname, '../../../../backend/services/library')
  const sources = readdirSync(lib).filter(f => /^live_fetch.*\.py$/.test(f)).map(f => readFileSync(resolve(lib, f), 'utf8'))

  it('words every audit decision the backend writes', () => {
    const ledger = readFileSync(resolve(lib, 'live_fetch_ledger.py'), 'utf8')
    const tuple = /^DECISIONS = \(([^)]*)\)/m.exec(ledger)
    expect(tuple).not.toBeNull()
    const decisions = [...tuple![1].matchAll(/"([a-z_]+)"/g)].map(m => m[1])
    expect(decisions.length).toBeGreaterThan(0)
    expect(decisions.filter(d => !(d in DECISIONS))).toEqual([])
  })

  it('words every reason and switch key the backend defines', () => {
    // Module-level code constants (NAME = "code"); TOOL is the tool's name and
    // CHANGED a decision, not reasons.
    const codes = new Set<string>()
    for (const src of sources) {
      for (const m of src.matchAll(/^([A-Z_]+) = "([a-z_]+)"$/gm)) {
        if (m[1] !== 'TOOL' && !(m[2] in DECISIONS)) codes.add(m[2])
      }
    }
    expect(codes.size).toBeGreaterThan(20)
    expect([...codes].filter(c => !(c in REASONS)).sort()).toEqual([])
  })
})

describe('audit time', () => {
  it('shows ISO date and time', () => {
    expect(auditWhen('2026-12-20T14:05:00')).toBe('2026-12-20 14:05')
    expect(auditWhen('nonsense')).toBe('nonsense')
  })
})
