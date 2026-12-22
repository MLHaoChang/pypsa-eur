import { useEffect, useState } from 'react'
import { Navigate, Outlet, useLocation } from 'react-router-dom'
import { useAuth } from './AuthProvider'

// How long the check may take before the screen says why it is still there.
const SLOW_CHECK_MS = 15_000

function AuthLoadingScreen() {
  const [slow, setSlow] = useState(false)
  useEffect(() => {
    const id = setTimeout(() => setSlow(true), SLOW_CHECK_MS)
    return () => clearTimeout(id)
  }, [])
  return (
    <div className="min-h-screen bg-bg text-text flex items-center justify-center px-6">
      <div className="w-full max-w-md rounded-2xl border border-border bg-panel p-6 text-center shadow-sm">
        <p className="text-sm font-medium">Checking your session…</p>
        <div role="status">
          {slow && (
            <p className="mt-2 text-xs text-muted">
              The server is not answering properly yet. Still trying.
            </p>
          )}
        </div>
      </div>
    </div>
  )
}

export default function RequireAuth() {
  const location = useLocation()
  const { status } = useAuth()

  if (status === 'loading') {
    return <AuthLoadingScreen />
  }

  if (status !== 'authenticated') {
    const from = `${location.pathname}${location.search}${location.hash}`
    return <Navigate to="/login" replace state={{ from }} />
  }

  return <Outlet />
}
