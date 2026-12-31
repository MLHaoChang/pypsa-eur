import { type ReactNode, useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react'
import { type QueryClient, useQueryClient } from '@tanstack/react-query'
import axios from 'axios'
import { authApi, type AuthUser } from '../api/auth'
import { hasAdminConsoleAccess } from '../pages/admin/helpers'
import { useAuthMode } from './AuthModeProvider'
import { retryDelayMs, takeBootAnswer } from './bootAnswers'
import { localAdminUser } from './localMode'
import { loginWithPassword } from './requests'
import { USER_SCOPED_ROOTS } from '../utils/queryKeys'
import { useDesignGoalStore } from '../store/designGoalStore'
import { clearImprovePrefill } from '../pages/hubDesign/improvePrefill'

import { AuthContext, type AuthContextValue, type AuthStatus } from './authContext'

function isUnauthorized(error: unknown): boolean {
  return axios.isAxiosError(error) && error.response?.status === 401
}

/** Drops the cached data of the user who was signed in, so the next user never sees it (SC-07 J5). */
export function dropUserScopedQueries(qc: QueryClient): void {
  USER_SCOPED_ROOTS.forEach(root => qc.removeQueries({ queryKey: [root] }))
  // An Improve card's hand-over to Expert belongs to the user who made it.
  clearImprovePrefill()
  // So does a goal of the integrated design that is typed and not saved.
  useDesignGoalStore.setState({ edits: {}, request: null })
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const { authEnabled, ready: authModeReady, unreachable: healthUnreachable, retry: retryHealth } = useAuthMode()
  const qc = useQueryClient()
  const [user, setUserState] = useState<AuthUser | null>(null)
  // The id last signed in; undefined before the first answer. A change drops user-scoped queries before any render.
  const signedIn = useRef<string | null | undefined>(undefined)
  const setUser = useCallback((next: AuthUser | null) => {
    const id = next?.id ?? null
    if (signedIn.current !== undefined && signedIn.current !== id) dropUserScopedQueries(qc)
    signedIn.current = id
    setUserState(next)
  }, [qc])
  // Every check, sign-in and sign-out takes the next number, so an answer to an
  // older check never overwrites what came after it.
  const latest = useRef(0)
  const [status, setStatus] = useState<AuthStatus>('loading')
  const [failures, setFailures] = useState(0)
  const asking = useRef(0)

  const refresh = useCallback(async (): Promise<AuthUser | null> => {
    if (healthUnreachable) {
      await retryHealth()
      return null
    }
    const turn = ++latest.current
    if (!authEnabled) {
      // A synthetic admin, not null. `null` made hasAdminConsoleAccess(null)
      // false, so /admin/* bounced to /projects — but a local user owns their
      // machine and the admin console is where the settings live.
      const local = localAdminUser()
      setUser(local)
      setStatus('authenticated')
      return local
    }

    asking.current += 1
    try {
      const nextUser = takeBootAnswer('me') ?? await authApi.me()
      if (turn !== latest.current) return null
      setUser(nextUser)
      setStatus('authenticated')
      setFailures(0)
      return nextUser
    } catch (error) {
      if (turn !== latest.current) return null
      if (isUnauthorized(error)) {
        setUser(null)
        setStatus('unauthenticated')
        setFailures(0)
      } else if (!signedIn.current) {
        // Only a 401 says "signed out". Any other failure says nothing about the session: ask again.
        setStatus('unreachable')
        setFailures(n => n + 1)
      }
      return null
    } finally {
      asking.current -= 1
    }
  }, [authEnabled, healthUnreachable, retryHealth, setUser])

  useEffect(() => {
    if (failures === 0) return
    // While "Try again" still waits for its answer, that question is enough: if it fails, the next try is armed then.
    const timer = setTimeout(() => { if (!asking.current) void refresh() }, retryDelayMs(failures))
    return () => clearTimeout(timer)
  }, [failures, refresh])

  useEffect(() => {
    if (!authModeReady) {
      setStatus(healthUnreachable ? 'unreachable' : 'loading')
      return
    }
    void refresh()
  }, [authModeReady, healthUnreachable, refresh])

  const login = useCallback(async (email: string, password: string): Promise<AuthUser> => {
    const response = await loginWithPassword(email, password)
    latest.current += 1
    setUser(response.user)
    setStatus('authenticated')
    setFailures(0)
    return response.user
  }, [setUser])

  const logout = useCallback(async (): Promise<void> => {
    latest.current += 1
    setFailures(0)
    try {
      if (authEnabled) {
        await authApi.logout()
      }
    } finally {
      latest.current += 1 // also for a check that started while this waited
      setUser(null)
      setStatus(authEnabled ? 'unauthenticated' : 'authenticated')
    }
  }, [authEnabled, setUser])

  const value = useMemo<AuthContextValue>(() => ({
    user,
    status,
    isAuthenticated: status === 'authenticated',
    isAdmin: hasAdminConsoleAccess(user),
    login,
    logout,
    refresh,
  }), [login, logout, refresh, status, user])

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}

/**
 * Whether the signed-in user may do what the backend's `_require_super_admin`
 * guards (the shared API key and model settings). Unlike `isAdmin` it excludes
 * org admins. False while nobody is signed in or no provider is mounted.
 */
export function useIsSuperAdmin(): boolean {
  return useContext(AuthContext)?.user?.is_super_admin === true
}

/** 'unknown' while the session's user is still being read, so a caller can show nothing instead of the wrong variant. */
export function useSuperAdminState(): 'unknown' | 'yes' | 'no' {
  const ctx = useContext(AuthContext)
  if (ctx?.status === 'loading' || ctx?.status === 'unreachable') return 'unknown'
  return ctx?.user?.is_super_admin === true ? 'yes' : 'no'
}

export function useAuth(): AuthContextValue {
  const context = useContext(AuthContext)
  if (!context) {
    throw new Error('useAuth must be used within an AuthProvider')
  }
  return context
}

/**
 * The signed-in user's id, or null when signed out or outside an
 * AuthProvider (local mode, isolated tests). For per-user browser state that
 * must not throw where `useAuth` would.
 */
export function useAuthUserId(): string | null {
  return useContext(AuthContext)?.user?.id ?? null
}
