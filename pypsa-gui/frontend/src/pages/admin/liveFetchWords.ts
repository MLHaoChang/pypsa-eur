// Live lookup (SCU 05 L4 PR4c2b): the words the Admin page shows for the
// backend's codes, so no code reaches the admin as-is (UX (57) plan GO, 4–6).

export const DECISIONS: Record<string, string> = {
  attempt: 'Started',
  allowed: 'Allowed',
  refused: 'Refused',
  cut: 'Cut short',
  aborted: 'Stopped',
  changed: 'Setting changed',
}

export const REASONS: Record<string, string> = {
  // Why a lookup was refused, cut or stopped (the error kinds).
  live_fetch_disabled: 'Live lookup is off',
  live_fetch_host_not_allowed: 'Host not on your list',
  live_fetch_url_refused: 'Address refused',
  live_fetch_address_refused: 'Network address refused',
  live_fetch_redirect_refused: 'Redirect refused',
  live_fetch_link_refused: 'Link refused',
  live_fetch_links_capped: 'Too many links on the page',
  live_fetch_too_large: 'Page too large',
  live_fetch_content_type: 'Not a page or document it can read',
  live_fetch_encoding_refused: 'Encoding refused',
  live_fetch_tls_failed: 'Secure connection failed',
  live_fetch_timeout: 'Timed out',
  live_fetch_upstream_error: 'The site returned an error',
  live_fetch_rate_limited: 'Too many requests to this host',
  live_fetch_budget_exhausted: 'Daily budget used up',
  live_fetch_budget_release_failed: 'Budget could not be released',
  live_fetch_card_stale: 'Confirmation expired',
  live_fetch_settings_moved: 'Settings changed meanwhile',
  live_fetch_audit_failed: 'Could not be audited',
  // Which switch held it off.
  deployment_opt_in: 'Deployment not opted in',
  deployment_suspended: 'Suspended for every organization',
  suspended: 'Suspended for every organization',
  org_disabled: 'Off for your organization',
  audit_key_missing: 'Audit key not set',
  sandbox_unsupported: 'Server cannot sandbox lookups',
  process_capability: 'Server cannot sandbox lookups',
  root_process: 'Server runs as root',
  no_org: 'No organization',
  not_org_member: 'Not a member of the organization',
  no_chat_turn: 'Not asked from a chat',
  // Which setting a "changed" row changed.
  org_enabled: 'Live lookup for your organization',
  org_hosts: 'Hosts',
  org_caps: 'Daily budget',
}

/** "Refused"; an unknown code still reads as a word, never as blank. */
export function decisionWords(decision: string): string {
  return DECISIONS[decision] ?? 'Other'
}

/** "Timed out"; an unknown code shows as "Other (code)" so it can be looked up. */
export function reasonWords(reason: string | null | undefined): string {
  if (!reason) return ''
  return REASONS[reason] ?? `Other (${reason})`
}

/** "2026-12-20 14:05" in the viewer's time zone (#1327); the raw text when unreadable. */
export function auditWhen(iso: string): string {
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return iso
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`
}

const REGIONS = (() => {
  try {
    return new Intl.DisplayNames(['en'], { type: 'region' })
  } catch {
    return null
  }
})()

/** "Germany" for "DE"; the code itself when the browser has no name for it. */
export function countryName(code: string): string {
  try {
    return REGIONS?.of(code.toUpperCase()) ?? code
  } catch {
    return code
  }
}

export const MIB = 1024 * 1024

/** A cap the admin typed: null means "use the deployment's ceiling".
 *  Returns the value, or a whole-sentence error. */
export function parseCap(
  raw: string,
  ceiling: number,
  unit: string,
): { value: number | null } | { error: string } {
  const text = raw.trim()
  if (text === '') return { value: null }
  if (!/^\d+$/.test(text) || Number(text) < 1) {
    return { error: `Enter a whole number of ${unit} of 1 or more, or leave it empty to use the deployment's ceiling.` }
  }
  const value = Number(text)
  if (value > ceiling) {
    return { error: `This is above the deployment's ceiling of ${ceiling.toLocaleString('en-GB')} ${unit}. Enter ${ceiling.toLocaleString('en-GB')} or less.` }
  }
  return { value }
}
