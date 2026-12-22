import { useState, type ReactNode } from 'react'
import { Navigate, Outlet, useLocation } from 'react-router-dom'
import { useAuth } from './AuthProvider'

function AuthScreen({ children }: { children: ReactNode }) {
  return (
    <div className="min-h-screen bg-bg text-text flex items-center justify-center px-6">
      <div className="w-full max-w-md rounded-2xl border border-border bg-panel p-6 text-center shadow-sm">
        {children}
      </div>
    </div>
  )
}

function ServerUnreachable({ check }: { check: () => Promise<unknown> }) {
  const [checking, setChecking] = useState(false)
  const tryAgain = async () => {
    if (checking) return
    setChecking(true)
    await check()
    setChecking(false)
  }
  return (
    <AuthScreen>
      <div role="status">
        <p className="text-sm font-medium">The server can’t be reached</p>
        <p className="mt-1 text-xs text-muted">This page tries again by itself and opens when the server answers.</p>
      </div>
      <button type="button" onClick={() => void tryAgain()} aria-disabled={checking}
        className="mt-4 rounded border border-border px-3 py-1.5 text-xs hover:border-accent hover:text-accent aria-disabled:opacity-50">
        {checking ? 'Checking…' : 'Try again'}
      </button>
    </AuthScreen>
  )
}

export default function RequireAuth() {
  const location = useLocation()
  const { status, refresh } = useAuth()

  if (status === 'loading') {
    return <AuthScreen><p className="text-sm font-medium">Checking your session…</p></AuthScreen>
  }

  if (status === 'unreachable') {
    return <ServerUnreachable check={refresh} />
  }

  if (status !== 'authenticated') {
    const from = `${location.pathname}${location.search}${location.hash}`
    return <Navigate to="/login" replace state={{ from }} />
  }

  return <Outlet />
}
