import { type ReactNode, useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react'
import { type QueryClient, useQueryClient } from '@tanstack/react-query'
import axios from 'axios'
import { authApi, type AuthUser } from '../api/auth'
import { hasAdminConsoleAccess } from '../pages/admin/helpers'
import { useAuthMode } from './AuthModeProvider'
import { localAdminUser } from './localMode'
import { loginWithPassword } from './requests'
import { USER_SCOPED_ROOTS } from '../utils/queryKeys'
import { clearImprovePrefill } from '../pages/hubDesign/improvePrefill'

import { AuthContext, type AuthContextValue, type AuthStatus } from './authContext'

function isUnauthorized(error: unknown): boolean {
  return axios.isAxiosError(error) && error.response?.status === 401
}

// Waits between two tries to read the signed-in user: 2 s, 4 s, 8 s … 30 s at most.
const RETRY_FIRST_MS = 2_000
const RETRY_MAX_MS = 30_000

/** Drops the cached data of the user who was signed in, so the next user never sees it (SC-07 J5). */
export function dropUserScopedQueries(qc: QueryClient): void {
  USER_SCOPED_ROOTS.forEach(root => qc.removeQueries({ queryKey: [root] }))
  // An Improve card's hand-over to Expert belongs to the user who made it.
  clearImprovePrefill()
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const { authEnabled, ready: authModeReady } = useAuthMode()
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
  const [status, setStatus] = useState<AuthStatus>('loading')

  // One retry at a time. Every read, sign-in and sign-out takes the next number,
  // so an answer to an older read never overwrites what came after it.
  const latest = useRef(0)
  const retryTimer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined)
  const begin = useCallback((): number => {
    clearTimeout(retryTimer.current)
    return ++latest.current
  }, [])

  const read = useCallback(async (wait: number): Promise<AuthUser | null> => {
    const turn = begin()
    if (!authEnabled) {
      // A synthetic admin, not null. `null` made hasAdminConsoleAccess(null)
      // false, so /admin/* bounced to /projects — but a local user owns their
      // machine and the admin console is where the settings live.
      const local = localAdminUser()
      setUser(local)
      setStatus('authenticated')
      return local
    }

    try {
      const nextUser = await authApi.me()
      if (turn !== latest.current) return null
      setUser(nextUser)
      setStatus('authenticated')
      return nextUser
    } catch (error) {
      if (turn !== latest.current) return null
      if (isUnauthorized(error)) {
        setUser(null)
        setStatus('unauthenticated')
        return null
      }
      // Only a 401 says that nobody is signed in. A server that is busy or
      // restarting says nothing about it: keep the state and ask again.
      retryTimer.current = setTimeout(() => {
        void read(Math.min(wait * 2, RETRY_MAX_MS))
      }, wait)
      return null
    }
  }, [authEnabled, begin, setUser])

  const refresh = useCallback(() => read(RETRY_FIRST_MS), [read])

  useEffect(() => () => { begin() }, [begin])

  useEffect(() => {
    if (!authModeReady) {
      setStatus('loading')
      return
    }
    void refresh()
  }, [authModeReady, refresh])

  const login = useCallback(async (email: string, password: string): Promise<AuthUser> => {
    const response = await loginWithPassword(email, password)
    begin()
    setUser(response.user)
    setStatus('authenticated')
    return response.user
  }, [begin, setUser])

  const logout = useCallback(async (): Promise<void> => {
    begin()
    try {
      if (authEnabled) {
        await authApi.logout()
      }
    } finally {
      setUser(null)
      setStatus(authEnabled ? 'unauthenticated' : 'authenticated')
    }
  }, [authEnabled, begin, setUser])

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
  if (ctx?.status === 'loading') return 'unknown'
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
