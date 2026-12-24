import {
  createContext,
  type ReactNode,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
} from 'react'
import {
  authEnabled as authEnabledInitial,
  getAuthEnabled,
  setAuthEnabled,
} from './config'
import { retryDelayMs, START_UP_TIMEOUT_MS, takeBootAnswer } from './bootAnswers'

interface AuthModeContextValue {
  /** True once `/api/health` has answered. */
  ready: boolean
  /** `/api/health` failed and is being asked again; `ready` stays false. */
  unreachable: boolean
  /** Effective auth UI flag (env + runtime upgrade from backend). */
  authEnabled: boolean
  /** Force auth UI on (e.g. after a 401 from an auth-enabled API). */
  enableAuth: () => void
  /** Ask `/api/health` now instead of at the next automatic try; settles once that question has. */
  retry: () => Promise<void>
}

const AuthModeContext = createContext<AuthModeContextValue | null>(null)

export function AuthModeProvider({ children }: { children: ReactNode }) {
  const [enabled, setEnabled] = useState<boolean>(() => getAuthEnabled())
  const [ready, setReady] = useState(false)
  const answered = useRef(false)
  const [failures, setFailures] = useState(0)
  const asking = useRef(0)

  const enableAuth = useCallback(() => {
    setAuthEnabled(true)
    setEnabled(true)
  }, [])

  const retry = useCallback(async (): Promise<void> => {
    asking.current += 1
    try {
      let body = takeBootAnswer('health')
      if (!body) {
        const res = await fetch('/api/health', { credentials: 'same-origin', signal: AbortSignal.timeout(START_UP_TIMEOUT_MS) })
        if (!res.ok) throw new Error(`health ${res.status}`)
        body = (await res.json()) as { auth_enabled?: boolean }
      }
      // The backend is AUTHORITATIVE about its own mode, in BOTH
      // directions. This used to be a one-way ratchet (only ever turning
      // auth ON), which dead-ended every single-user install: the env flag
      // defaults to enabled, so the SPA gated every route behind a login
      // that a backend without an auth DB cannot serve — /api/auth/me 401s
      // and /api/auth/login 500s. The env flag is only the pre-flight
      // default for the window before health answers.
      if (typeof body.auth_enabled === 'boolean') {
        setAuthEnabled(body.auth_enabled)
        setEnabled(body.auth_enabled)
      }
      answered.current = true
      setFailures(0)
      setReady(true)
    } catch {
      // Not ready, so nothing behind the sign-in renders: without an answer
      // nobody knows whether this server has a login at all. Ask again.
      if (!answered.current) setFailures(n => n + 1)
    } finally {
      asking.current -= 1
    }
  }, [])

  useEffect(() => { void retry() }, [retry])

  useEffect(() => {
    if (failures === 0) return
    // While "Try again" still waits for its answer, that question is enough: if it fails, the next try is armed then.
    const timer = setTimeout(() => { if (!asking.current) void retry() }, retryDelayMs(failures))
    return () => clearTimeout(timer)
  }, [failures, retry])

  useEffect(() => {
    function onBackendRequiresAuth() {
      enableAuth()
    }
    window.addEventListener('pypsa-auth-backend-required', onBackendRequiresAuth)
    return () => {
      window.removeEventListener('pypsa-auth-backend-required', onBackendRequiresAuth)
    }
  }, [enableAuth])

  const value = useMemo<AuthModeContextValue>(
    () => ({ ready, unreachable: failures > 0, authEnabled: enabled, enableAuth, retry }),
    [enableAuth, enabled, failures, ready, retry],
  )

  return <AuthModeContext.Provider value={value}>{children}</AuthModeContext.Provider>
}

export function useAuthMode(): AuthModeContextValue {
  const ctx = useContext(AuthModeContext)
  if (!ctx) {
    // Fallback for tests / early calls — mirror the module flag.
    return {
      ready: true, unreachable: false, retry: async () => {},
      authEnabled: authEnabledInitial,
      enableAuth: () => setAuthEnabled(true),
    }
  }
  return ctx
}
