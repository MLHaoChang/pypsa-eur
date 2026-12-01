import type { AuthUser } from '../../api/auth'
import type { AdminUser } from '../../api/admin'

const ROLE_ORDER: Record<string, number> = {
  admin: 0,
  member: 1,
}

export function hasAdminConsoleAccess(user: Pick<AuthUser, 'is_super_admin' | 'role'> | null | undefined): boolean {
  return Boolean(user?.is_super_admin || user?.role === 'admin')
}

export function getAdminDefaultPath(user: Pick<AuthUser, 'is_super_admin'> | null | undefined): string {
  return user?.is_super_admin ? '/admin/users' : '/admin/organizations'
}

export function usersForOrganization(users: AdminUser[], orgId: string | null | undefined): AdminUser[] {
  if (!orgId) return []
  return users.filter(user => user.org_id === orgId)
}

export function sortAdminUsers(users: AdminUser[]): AdminUser[] {
  return [...users].sort((left, right) => {
    const orgCompare = (left.org_id ?? '').localeCompare(right.org_id ?? '')
    if (orgCompare !== 0) return orgCompare

    const roleCompare = (ROLE_ORDER[left.role ?? 'member'] ?? 9) - (ROLE_ORDER[right.role ?? 'member'] ?? 9)
    if (roleCompare !== 0) return roleCompare

    return left.email.localeCompare(right.email)
  })
}

// "2026-12-02 20:30 (in 24 hours)": a hand-over link's expiry in local time
// with a relative hint. Built by hand rather than with `toLocaleString`, which
// follows the OS regional setting (see `formatRelativeTime`).
export function formatLinkExpiry(iso: string, nowMs: number = Date.now()): string {
  const then = Date.parse(iso)
  if (Number.isNaN(then)) return iso
  const d = new Date(then)
  const pad = (n: number) => String(n).padStart(2, '0')
  const stamp = `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`
  const minutes = Math.round((then - nowMs) / 60_000)
  if (minutes <= 0) return `${stamp} (expired)`
  const hours = Math.round(minutes / 60)
  const days = Math.round(hours / 24)
  const hint = minutes < 60
    ? `in ${minutes} minute${minutes === 1 ? '' : 's'}`
    : hours < 48
      ? `in ${hours} hour${hours === 1 ? '' : 's'}`
      : `in ${days} days`
  return `${stamp} (${hint})`
}
