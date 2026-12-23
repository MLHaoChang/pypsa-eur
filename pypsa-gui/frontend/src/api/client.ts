import { noteResultsResponse } from '../store/resultsOutOfDate'
import axios, { AxiosError, AxiosHeaders, type InternalAxiosRequestConfig } from 'axios'
import toast from 'react-hot-toast'
import { appLog } from '../store/simulationStore'
import { getAuthEnabled, setAuthEnabled } from '../auth/config'
import { shouldRearmAuth, shouldRedirectWhenAuthDisabled } from '../auth/localMode'
import { CSRF_HEADER, needsCsrfHeader, readCsrfToken } from './csrf'
import { lockRefusalCode } from '../utils/lockState'
import { useUIStore } from '../store/uiStore'
import { PROJECT_MISMATCH, mismatchAllows, mismatchSentence } from '../utils/projectMismatch'
import { PROJECT_REPLACED } from '../utils/projectReplaced'

declare module 'axios' {
  interface AxiosRequestConfig {
    skipAuthRedirect?: boolean
    skipErrorToast?: boolean
    /** Sent by the page itself (autosave), not by a click. */
    background?: boolean
  }
}

export const client = axios.create({
  baseURL: '/api',
  timeout: 30000,
  withCredentials: true,
})

// URLs that the UI polls in the background — failures during a backend reload
// window must NOT pop a toast or tear down the React Query cache.
const QUIET_POLL_URLS = ['/network/undo/info', '/changelog', '/gridspine/']

function isQuietPoll(url: string | undefined, method: string): boolean {
  if (method !== 'GET') return false
  if (!url) return false
  return QUIET_POLL_URLS.some(p => url.startsWith(p))
}

/** Format FastAPI `detail` (string | validation array | object) for toasts/logs. */
export function formatApiDetail(detail: unknown, fallback = 'Unknown error'): string {
  if (detail == null) return fallback
  if (typeof detail === 'string') return detail
  if (Array.isArray(detail)) {
    const parts = detail.map((item) => {
      if (typeof item === 'string') return item
      if (item && typeof item === 'object') {
        const loc = Array.isArray((item as { loc?: unknown }).loc)
          ? (item as { loc: unknown[] }).loc.filter((x) => x !== 'body').join('.')
          : ''
        const msg = (item as { msg?: unknown }).msg
        if (typeof msg === 'string') return loc ? `${loc}: ${msg}` : msg
      }
      try {
        return JSON.stringify(item)
      } catch {
        return String(item)
      }
    })
    return parts.filter(Boolean).join('; ') || fallback
  }
  if (typeof detail === 'object') {
    const d = detail as { message?: unknown; msg?: unknown }
    if (typeof d.message === 'string') return d.message
    if (typeof d.msg === 'string') return d.msg
    try {
      return JSON.stringify(detail)
    } catch {
      return fallback
    }
  }
  return String(detail)
}

// Mutating endpoints whose 2xx responses we DON'T want spamming the Log tab.
// Preflight is fired by the Validate button + solver-settings panels on every
// open and produces nothing the user can act on — exclude it.
const QUIET_MUTATION_URLS = ['/simulation/preflight']

// Expected conflict codes — still log, but avoid toast spam. All three are
// STANDING conditions rather than incidents, which is the whole test for
// belonging here: while one holds, every autosave tick, canvas drag and
// solver-config change is refused, and one toast per refusal buries the
// workbench.
//
// `project_locked` — another user holds the edit lock. The read-only banner
// already names the holder and is the affordance the user can act on.
// `study_in_flight` — a save refused because an adequacy study is running is a
// structured 409 the caller handles; the project switch toasts its own
// 'busy-study' sentence, and autosave must not repeat it every interval.
//
// `project_mismatch` — the client-side refusal below, while this tab's project
// and the backend's binding disagree. ProjectMismatchBanner names both
// projects and offers the way out; a toast per refused write would bury it.
//
// `cost_basis_mismatch` — an asset save whose costs were typed under the other
// bus unit (05d). Only the edit cards and the creation form send the claim, and
// each toasts the backend's sentence itself; a second toast would repeat it.
//
// `source_not_available` — the Dispatch bound view's 422 for `?source=ac_pf`
// when no AC power flow is on record. A missing precondition, not a failed
// read: the tab shows it as "not run yet" with the switch to the LP dispatch,
// and retrying never helps, so a toast would only mislead.
//
// `project_context_replaced` — ProjectReplacedBanner says it once, with Reload.
const QUIET_TOAST_CODES = new Set([
  'solver_in_flight', 'project_locked', 'study_in_flight', PROJECT_MISMATCH,
  'cost_basis_mismatch', 'source_not_available', PROJECT_REPLACED,
])

// `project_lookup_unavailable`: the server refused a request because it could
// not look up its project. It passes by itself, so one toast covers what the
// page sends on its own (reads, autosave) until a request succeeds again. A
// change the user made always says that it was not carried out.
const PROJECT_LOOKUP_UNAVAILABLE = 'project_lookup_unavailable'
let lookupRefusalShown = false

const AUTH_API_PREFIX = '/auth/'
const AUTH_PAGES = new Set(['/login', '/set-password', '/reset-password'])

function notifyAuthBackendRequired(status: number): void {
  if (typeof window === 'undefined') return
  window.dispatchEvent(
    new CustomEvent('pypsa-auth-backend-required', { detail: { status } }),
  )
}

function forceLoginRedirect(): void {
  if (typeof window === 'undefined') return
  if (AUTH_PAGES.has(window.location.pathname)) return
  const currentPath = `${window.location.pathname}${window.location.search}${window.location.hash}`
  const nextQuery = currentPath && currentPath !== '/'
    ? `?next=${encodeURIComponent(currentPath)}`
    : ''
  // Full navigation remounts the SPA so a stale authEnabled=false HMR/session
  // cannot keep rendering the classic workbench.
  window.location.replace(`/login${nextQuery}`)
}

function shouldRedirectToLogin(error: unknown): boolean {
  if (!axios.isAxiosError(error)) return false
  if (error.response?.status !== 401) return false
  if (error.config?.skipAuthRedirect) return false
  const url = error.config?.url ?? ''
  if (url.startsWith(AUTH_API_PREFIX)) return false
  if (typeof window === 'undefined') return false
  if (AUTH_PAGES.has(window.location.pathname)) return false

  // Was: `detail.includes('Authentication required') || getAuthEnabled()`. The
  // detail check existed to override a stale compile-time flag, but the flag is
  // now authoritative because AuthModeProvider syncs it from /api/health — and
  // in local mode the detail branch redirected to a /login page that does not
  // exist. Gated on the flag anyway, the detail branch is unreachable, so it is
  // dropped rather than left reading as a second condition.
  return shouldRedirectWhenAuthDisabled(getAuthEnabled())
}

// ── CSRF double-submit (backend Step 0a) ────────────────────────────────────
// Every state-changing /api request from an authenticated session must echo the
// CSRF cookie back in a header, or the backend refuses it with 403. See
// `./csrf` for why the cookie is readable by script — that is the mechanism,
// not an oversight.
client.interceptors.request.use((config) => {
  if (!needsCsrfHeader(config.method)) return config
  const token = readCsrfToken()
  if (token) config.headers.set(CSRF_HEADER, token)
  return config
})

// ── Tab / backend project mismatch (A2, deferred spec 2026-09-28 §2.1) ────
// While `projectMismatch` is set, a write from this tab would land in the
// OTHER project's live network. Refuse it here, before it leaves, with the
// same shape a backend 409 has, so every caller's existing error path (and
// the response interceptor below, which logs it quietly) handles it. Reads
// always pass; `mismatchAllows` keeps Switch, chat, settings and auth open.
client.interceptors.request.use((config: InternalAxiosRequestConfig) => {
  const m = useUIStore.getState().projectMismatch
  if (!m || mismatchAllows(config.method, config.url, m)) return config
  const message = mismatchSentence(m)
  console.warn(`[${PROJECT_MISMATCH}] ${(config.method ?? '').toUpperCase()} ${config.url} refused: ${message}`)
  const response = {
    status: 409,
    statusText: 'Conflict',
    headers: new AxiosHeaders(),
    config,
    data: { detail: { error_kind: PROJECT_MISMATCH, message } },
  }
  return Promise.reject(new AxiosError(
    message, AxiosError.ERR_BAD_REQUEST, config, undefined, response))
})

client.interceptors.response.use(
  (res) => {
    lookupRefusalShown = false
    noteResultsResponse(res.config.url, res.status, res.headers)
    const method = (res.config.method ?? '').toUpperCase()
    if (['POST', 'PUT', 'DELETE', 'PATCH'].includes(method)) {
      const url = res.config.url ?? ''
      const quiet = QUIET_MUTATION_URLS.some(p => url.startsWith(p))
      if (!quiet && (!url.includes('/timeseries') || url.includes('/upload'))) {
        appLog('INFO', `${method} ${url} → ${res.status}`)
      }
    }
    return res
  },
  (err) => {
    const data = err.response?.data
    const status = err.response?.status as number | undefined
    // A structured refusal carries its kind as `detail.error_kind` (the
    // solver-in-flight and study-in-flight 409s); the middleware 409 carries
    // a top-level `code`. Either names a quiet-toast code.
    const code =
      typeof data?.code === 'string'
        ? data.code
        : typeof data?.detail?.error_kind === 'string'
          ? (data.detail.error_kind as string)
          : undefined
    if (code === PROJECT_REPLACED) {
      const ui = useUIStore.getState()
      ui.setProjectReplaced(ui.currentProject)
    }
    const msg = formatApiDetail(data?.detail ?? err.message)
    const method = (err.config?.method ?? '').toUpperCase()
    const url = err.config?.url ?? ''

    // getAuthEnabled() is false in local mode BECAUSE /api/health said so, which
    // is exactly the "backend reported auth_enabled: false" signal that must
    // suppress the ratchet. Everywhere else it stays live.
    if (shouldRearmAuth(status, String(msg), !getAuthEnabled())) {
      setAuthEnabled(true)
      notifyAuthBackendRequired(status ?? 401)
    }

    if (shouldRedirectToLogin(err)) {
      forceLoginRedirect()
      return Promise.reject(err)
    }

    // A missing/stale CSRF token is recoverable without signing out: `GET
    // /auth/me` re-mints the cookie whenever it is absent. Fire it once and
    // tell the user to retry, rather than surfacing a bare 403 that reads like
    // a permissions problem — which is what a session predating the CSRF
    // change, or one whose token cookie was cleared, would otherwise look like.
    if (status === 403 && code === 'csrf_token_invalid') {
      void client.get('/auth/me', { skipErrorToast: true, skipAuthRedirect: true })
        .catch(() => undefined)
      appLog('ERROR', `${method} ${url} — CSRF token missing; refreshed, retry the action`)
      toast.error('Your session token expired. Please retry that action.')
      return Promise.reject(err)
    }

    if (
      status === 401
      && String(msg).includes('Authentication required')
    ) {
      // Already on an auth page, or redirect skipped — don't toast-spam.
      return Promise.reject(err)
    }

    // Quiet poll endpoints (undo/info, changelog) silently fail during the
    // brief uvicorn --reload window. They'll succeed on the next interval; no
    // need to log an error or pop a toast.
    if (!isQuietPoll(url, method) && !err.config?.skipErrorToast) {
      // `code` covers the emitters that set a top-level one (the solver gate,
      // the write middleware). `lockRefusalCode` covers the two that carry the
      // kind inside `detail` instead — the route-edge and enqueue lock
      // refusals — which the top-level read alone cannot see.
      const quietKey = code ?? lockRefusalCode(data)
      appLog('ERROR', `${method} ${url} — ${msg}${quietKey ? ` [${quietKey}]` : ''}`)
      const refusedLookup = quietKey === PROJECT_LOOKUP_UNAVAILABLE
      const repeated = refusedLookup && lookupRefusalShown
        && (method === 'GET' || err.config?.background)
      if (refusedLookup) lookupRefusalShown = true
      if (!repeated && (!quietKey || !QUIET_TOAST_CODES.has(quietKey))) {
        toast.error(msg, { id: msg })
      }
    } else if (!isQuietPoll(url, method)) {
      // P30 (B8): the caller shows this failure itself (`skipErrorToast`),
      // but it still leaves a line in the app log — at INFO, never ERROR.
      appLog('INFO', `${method} ${url} — ${msg} [no toast]`)
    }
    return Promise.reject(err)
  },
)

export default client
