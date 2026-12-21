import { Link, NavLink, Navigate, Route, Routes } from 'react-router-dom'
import { useAuth } from '../../auth/AuthProvider'
import { getAdminDefaultPath } from './helpers'
import EmailSettingsPage from './EmailSettingsPage'
import LegacyMigratePage from './LegacyMigratePage'
import LiveFetchPage from './LiveFetchPage'
import OrgsPage from './OrgsPage'
import UsersPage from './UsersPage'
import { useUIStore } from '../../store/uiStore'

const NAV_ITEMS = [
  { to: '/admin/users', label: 'Users' },
  { to: '/admin/organizations', label: 'Organizations' },
  { to: '/admin/legacy-migrate', label: 'Legacy migrate' },
  { to: '/admin/email-settings', label: 'Email settings' },
  { to: '/admin/live-lookup', label: 'Live lookup' },
]

export default function AdminLayout() {
  const { user } = useAuth()
  const defaultPath = getAdminDefaultPath(user)
  const dark = useUIStore(st => st.theme) === 'dark'

  return (
    // The admin console follows the workspace theme, like the projects home —
    // see index.css for what data-pypsa-surface pins.
    <div
      className={`min-h-screen bg-[var(--brand-bg)] text-[var(--brand-ink)] ${dark ? '[color-scheme:dark]' : '[color-scheme:light]'}`}
      data-pypsa-surface={dark ? 'brand-dark' : 'brand-light'}
    >
      <div className="mx-auto flex min-h-screen max-w-7xl flex-col gap-6 px-6 py-6 lg:flex-row lg:px-8 lg:py-8">
        <aside className="flex w-full flex-col justify-between gap-8 rounded-[32px] border border-[var(--brand-line)] bg-[var(--brand-band)] p-8 text-[var(--brand-ink)] shadow-[var(--brand-card-shadow)] lg:max-w-[320px]">
          <div className="space-y-6">
            <div className="space-y-3">
              <p className="text-xs font-semibold uppercase tracking-[0.24em] text-[var(--brand-ink)]">PyPSA Studio</p>
              <h1 className="text-4xl font-semibold tracking-[-0.03em]">Admin console</h1>
              <p className="text-sm leading-6 text-[var(--brand-ink-dim)]">
                Manage organizations, onboard users, migrate legacy projects, and verify outbound email delivery.
              </p>
            </div>
            <div className="rounded-3xl border border-[var(--brand-line)] bg-[var(--brand-surface-2)] p-5">
              <p className="text-xs font-semibold uppercase tracking-[0.2em] text-[var(--brand-ink)]">Signed in as</p>
              <p className="mt-2 break-all text-sm font-medium text-[var(--brand-ink)]">{user?.email ?? 'unknown user'}</p>
              <p className="mt-2 text-xs text-[var(--brand-ink-dim)]">
                {user?.is_super_admin ? 'Super-admin' : 'Organization admin'}
              </p>
            </div>
            <nav className="space-y-2">
              {NAV_ITEMS.map(item => (
                <NavLink
                  key={item.to}
                  to={item.to}
                  className={({ isActive }) => (
                    `flex items-center justify-between rounded-2xl px-4 py-3 text-sm font-medium transition ${
                      isActive
                        ? 'bg-[var(--brand-accent)] text-[var(--brand-on-accent)]'
                        : 'border border-[var(--brand-line)] text-[var(--brand-ink)] hover:bg-[var(--brand-surface-2)]'
                    }`
                  )}
                >
                  <span>{item.label}</span>
                </NavLink>
              ))}
            </nav>
          </div>
          <div className="space-y-3">
            <Link
              className="inline-flex w-full items-center justify-center rounded-2xl border border-[var(--brand-line)] px-4 py-3 text-sm font-medium text-[var(--brand-ink)] transition hover:bg-[var(--brand-surface-2)]"
              to="/projects"
            >
              Back to projects
            </Link>
          </div>
        </aside>

        <main className="flex min-h-[70vh] flex-1 overflow-hidden rounded-[32px] border border-[var(--brand-line)] bg-[var(--brand-surface)] shadow-[var(--brand-card-shadow)]">
          <Routes>
            <Route element={<Navigate replace to={defaultPath} />} index />
            <Route element={<UsersPage />} path="users" />
            <Route element={<OrgsPage />} path="organizations" />
            <Route element={<LegacyMigratePage />} path="legacy-migrate" />
            <Route element={<EmailSettingsPage />} path="email-settings" />
            <Route element={<LiveFetchPage />} path="live-lookup" />
            <Route element={<Navigate replace to={defaultPath} />} path="*" />
          </Routes>
        </main>
      </div>
    </div>
  )
}
