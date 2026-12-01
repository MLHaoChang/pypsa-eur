import { useEffect, useMemo, useState, type FormEvent } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import toast from 'react-hot-toast'
import { adminApi, type CreateAdminUserPayload, type OrgRole } from '../../api/admin'
import { useAuth } from '../../auth/AuthProvider'
import {
  Btn,
  Field,
  PageBody,
  PageHeader,
  PageSection,
  RowGrid,
  StatCard,
  Tag,
} from '../../components/PageKit'
import { sortAdminUsers } from './helpers'

const USERS_QUERY_KEY = ['admin', 'users']
const ORGS_QUERY_KEY = ['admin', 'organizations']
const INPUT_CLASS_NAME = 'w-full rounded-xl border border-[var(--brand-line)] bg-[var(--brand-surface-2)] px-3 py-2 text-sm text-[var(--brand-ink)] outline-none transition focus:border-[var(--brand-accent)] focus:ring-2 focus:ring-[color-mix(in_srgb,var(--brand-accent)_28%,transparent)]'

interface ManualInvite {
  userId: string
  email: string
  /** Null for an org admin: the hand-over link is for super-admins only. */
  link: string | null
  expiresAt: string | null
  /** Set when a resend replaced an earlier link, which no longer works. */
  replacedEarlier: boolean
}

function roleTone(role: string | null): 'accent' | 'purple' | 'neutral' {
  if (role === 'admin') return 'purple'
  if (role === 'member') return 'accent'
  return 'neutral'
}

function statusTone(status: string): 'ok' | 'warn' | 'err' | 'neutral' {
  if (status === 'active') return 'ok'
  if (status === 'invited') return 'warn'
  if (status === 'disabled') return 'err'
  return 'neutral'
}

export default function UsersPage() {
  const queryClient = useQueryClient()
  const { user } = useAuth()
  const [email, setEmail] = useState('')
  const [role, setRole] = useState<OrgRole>('member')
  const [orgId, setOrgId] = useState('')

  const { data: users = [], isLoading: isLoadingUsers } = useQuery({
    queryKey: USERS_QUERY_KEY,
    queryFn: adminApi.listUsers,
    staleTime: 10_000,
  })
  const { data: organizations = [] } = useQuery({
    queryKey: ORGS_QUERY_KEY,
    queryFn: adminApi.listOrganizations,
    staleTime: 10_000,
  })

  useEffect(() => {
    if (!user) return
    if (!user.is_super_admin) {
      setOrgId(user.org_id ?? '')
      return
    }
    if (!orgId) {
      setOrgId(user.org_id ?? organizations[0]?.id ?? '')
    }
  }, [orgId, organizations, user])

  const sortedUsers = useMemo(() => sortAdminUsers(users), [users])
  const organizationsById = useMemo(
    () => new Map(organizations.map(organization => [organization.id, organization.name])),
    [organizations],
  )
  const invitedCount = sortedUsers.filter(row => row.status === 'invited').length
  const orgAdminCount = sortedUsers.filter(row => row.role === 'admin').length
  const representedOrgCount = new Set(sortedUsers.map(row => row.org_id).filter(Boolean)).size

  // Held in memory only: once dismissed (or the page reloads) the link is gone.
  const [manualInvite, setManualInvite] = useState<ManualInvite | null>(null)

  const [copied, setCopied] = useState(false)

  async function copyInviteLink(link: string) {
    try {
      await navigator.clipboard.writeText(link)
      setCopied(true)
      window.setTimeout(() => setCopied(false), 2000)
    } catch {
      toast.error('Could not copy. Select the link and copy it by hand.')
    }
  }

  const createUser = useMutation({
    mutationFn: async () => {
      setManualInvite(null)
      setCopied(false)
      const payload: CreateAdminUserPayload = {
        email: email.trim(),
        role,
      }
      if (user?.is_super_admin) {
        payload.org_id = orgId || null
      }
      return adminApi.createUser(payload)
    },
    onSuccess: async (createdUser) => {
      if (createdUser.email_sent) {
        setManualInvite(null)
        toast.success(`Invitation sent to ${createdUser.email}.`)
      } else {
        // No email went out: say so in a notice that stays until dismissed,
        // and hand a super-admin the link instead of claiming an invitation went.
        setManualInvite({
          userId: createdUser.id,
          email: createdUser.email,
          link: createdUser.set_password_link ?? null,
          expiresAt: createdUser.set_password_expires_at ?? null,
          replacedEarlier: false,
        })
      }
      setEmail('')
      setRole('member')
      await queryClient.invalidateQueries({ queryKey: USERS_QUERY_KEY })
    },
  })

  const resendInvite = useMutation({
    mutationFn: (userId: string) => adminApi.resendSetPassword(userId),
    onSuccess: (result, userId) => {
      if (result.email_sent || !result.set_password_link) {
        toast.success('Set-password email re-sent.')
        return
      }
      setCopied(false)
      setManualInvite({
        userId,
        email: sortedUsers.find(row => row.id === userId)?.email ?? 'this user',
        link: result.set_password_link,
        expiresAt: result.set_password_expires_at ?? null,
        replacedEarlier: true,
      })
    },
  })

  const revokeInvite = useMutation({
    mutationFn: (userId: string) => adminApi.revokeSetPassword(userId),
    onSuccess: () => {
      setManualInvite(null)
      toast.success('Link revoked. It no longer works.')
    },
  })

  const canInvite = email.trim().length > 0 && (!user?.is_super_admin || Boolean(orgId))

  function handleCreateUser(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!canInvite) return
    createUser.mutate()
  }

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <PageHeader
        eyebrow="Admin / users"
        title="Users"
        subtitle="Invite new users into an organization, monitor status, and re-send password setup links when onboarding stalls."
      />
      <PageBody>
        <RowGrid cols={4}>
          <StatCard accent eyebrow="Visible users" value={sortedUsers.length} sub="Scoped by your admin permissions" />
          <StatCard eyebrow="Invited" value={invitedCount} sub="Pending password setup" />
          <StatCard eyebrow="Org admins" value={orgAdminCount} sub="Users with elevated org access" />
          <StatCard eyebrow="Organizations" value={representedOrgCount} sub="Represented in this view" />
        </RowGrid>

        <PageSection
          title="Invite user"
          hint={user?.is_super_admin ? 'Super-admins can invite into any organization.' : 'Org admins can invite users only into their own organization.'}
        >
          <form className="grid gap-4 md:grid-cols-[minmax(0,2fr)_180px_220px_auto]" onSubmit={handleCreateUser}>
            <Field label="Email">
              <input
                className={INPUT_CLASS_NAME}
                onChange={event => setEmail(event.target.value)}
                placeholder="new.user@example.com"
                type="email"
                value={email}
              />
            </Field>
            <Field label="Role">
              <select
                className={INPUT_CLASS_NAME}
                onChange={event => setRole(event.target.value as OrgRole)}
                value={role}
              >
                <option value="member">Member</option>
                <option value="admin">Admin</option>
              </select>
            </Field>
            <Field label="Organization">
              <select
                className={INPUT_CLASS_NAME}
                disabled={!user?.is_super_admin || organizations.length === 0}
                onChange={event => setOrgId(event.target.value)}
                value={orgId}
              >
                {user?.is_super_admin && <option value="">Select organization…</option>}
                {organizations.map(organization => (
                  <option key={organization.id} value={organization.id}>
                    {organization.name}
                  </option>
                ))}
              </select>
            </Field>
            <div className="flex items-end">
              <Btn disabled={!canInvite || createUser.isPending || (user?.is_super_admin && organizations.length === 0)} type="submit" variant="primary">
                {createUser.isPending ? 'Inviting…' : 'Invite user'}
              </Btn>
            </div>
          </form>
          {manualInvite && !manualInvite.link && (
            <p className="mt-4 text-sm text-[var(--brand-warn)]" role="status">
              No email was sent to {manualInvite.email}: email is not set up on this server.
              Ask a super-admin to share a set-password link, or set up email.
            </p>
          )}
          {manualInvite?.link && (
            <div
              className="mt-4 rounded-xl border border-[var(--brand-warn)] bg-[var(--brand-surface-2)] p-3"
              role="status"
            >
              <p className="text-sm font-medium text-[var(--brand-warn)]">
                No email was sent to {manualInvite.email}: email is not set up on this server.
              </p>
              <p className="mt-1 text-sm text-[var(--brand-ink)]">
                Copy this link and give it to {manualInvite.email}:
              </p>
              <div className="mt-2 flex gap-2">
                <input
                  aria-label="Set-password link"
                  className={INPUT_CLASS_NAME}
                  onFocus={event => event.currentTarget.select()}
                  readOnly
                  value={manualInvite.link}
                />
                <Btn
                  aria-label="Copy set-password link"
                  onClick={() => void copyInviteLink(manualInvite.link ?? '')}
                  type="button"
                >
                  {copied ? 'Copied' : 'Copy link'}
                </Btn>
                <Btn
                  disabled={revokeInvite.isPending}
                  onClick={() => revokeInvite.mutate(manualInvite.userId)}
                  type="button"
                >
                  {revokeInvite.isPending ? 'Revoking…' : 'Revoke link'}
                </Btn>
                <Btn onClick={() => setManualInvite(null)} type="button">
                  Dismiss
                </Btn>
              </div>
              <p className="mt-2 text-xs text-[var(--brand-ink-dim)]">
                Anyone with this link can set {manualInvite.email}&apos;s password. It works once
                {manualInvite.expiresAt
                  ? `, until ${new Date(manualInvite.expiresAt).toLocaleString()}`
                  : ''}
                . It is shown only now.
                {manualInvite.replacedEarlier ? ' Any earlier link for this user no longer works.' : ''}
              </p>
            </div>
          )}
          {user?.is_super_admin && organizations.length === 0 && (
            <p className="mt-3 text-sm text-[var(--brand-ink-dim)]">
              Create an organization first before inviting users.
            </p>
          )}
        </PageSection>

        <PageSection
          title="Directory"
          count={sortedUsers.length}
          hint="Rows reflect the backend tenancy filters for your account."
        >
          {isLoadingUsers ? (
            <div className="rounded-2xl border border-dashed border-[var(--brand-line)] bg-[var(--brand-surface)] px-5 py-8 text-sm text-[var(--brand-ink-dim)]">
              Loading users…
            </div>
          ) : sortedUsers.length === 0 ? (
            <div className="rounded-2xl border border-dashed border-[var(--brand-line)] bg-[var(--brand-surface)] px-5 py-8 text-sm text-[var(--brand-ink-dim)]">
              No users are visible for this scope yet.
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="min-w-full border-separate border-spacing-y-2 text-sm">
                <thead>
                  <tr className="text-left text-xs uppercase tracking-[0.16em] text-[var(--brand-ink-dim)]">
                    <th className="px-3 pb-1 font-semibold">Email</th>
                    <th className="px-3 pb-1 font-semibold">Organization</th>
                    <th className="px-3 pb-1 font-semibold">Role</th>
                    <th className="px-3 pb-1 font-semibold">Status</th>
                    <th className="px-3 pb-1 font-semibold text-right">Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {sortedUsers.map(row => (
                    <tr key={row.id} className="rounded-2xl bg-[var(--brand-surface-2)] shadow-[inset_0_0_0_1px_var(--brand-line)]">
                      <td className="rounded-l-2xl px-3 py-3 align-middle">
                        <div className="font-medium text-[var(--brand-ink)]">{row.email}</div>
                        {row.is_super_admin && (
                          <div className="mt-1 text-xs text-[var(--brand-ink-dim)]">Super-admin</div>
                        )}
                      </td>
                      <td className="px-3 py-3 align-middle text-[var(--brand-ink-dim)]">
                        {row.org_id ? organizationsById.get(row.org_id) ?? row.org_id : '—'}
                      </td>
                      <td className="px-3 py-3 align-middle">
                        <Tag tone={roleTone(row.role)}>{row.role ?? 'none'}</Tag>
                      </td>
                      <td className="px-3 py-3 align-middle">
                        <Tag tone={statusTone(row.status)}>{row.status}</Tag>
                      </td>
                      <td className="rounded-r-2xl px-3 py-3 align-middle text-right">
                        <Btn
                          disabled={resendInvite.isPending && resendInvite.variables === row.id}
                          onClick={() => resendInvite.mutate(row.id)}
                          type="button"
                        >
                          {resendInvite.isPending && resendInvite.variables === row.id
                            ? 'Sending…'
                            : 'Resend set-password'}
                        </Btn>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </PageSection>
      </PageBody>
    </div>
  )
}
