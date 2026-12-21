import client from './client'

export type OrgRole = 'admin' | 'member'

export interface AdminOrganization {
  id: string
  name: string
}

export interface AdminUser {
  id: string
  email: string
  status: string
  is_super_admin: boolean
  org_id: string | null
  role: OrgRole | null
}

export interface CreatedAdminUser extends AdminUser {
  email_sent: boolean
  /** Present only for a super-admin when no email went out; give it to the
   *  invitee yourself. Works once, until `set_password_expires_at`. */
  set_password_link?: string
  set_password_expires_at?: string | null
  warning?: string
}

export interface ResendSetPasswordResult {
  ok: true
  email_sent: boolean
  set_password_link?: string
  set_password_expires_at?: string | null
}

export interface CreateAdminUserPayload {
  email: string
  role: OrgRole
  org_id?: string | null
}

export interface LegacyProjectRow {
  name: string
  parent_project: string | null
  scenario_description: string | null
  // Split out of the description for a pre-0004 bundle. Present on
  // /api/projects/unclaimed too — the two routes serve the same data.
  scenario_type: string | null
  has_network: boolean
  descendant_names: string[]
}

export interface ClaimLegacyProjectPayload {
  owner_id: string
  member_ids: string[]
  include_descendants: boolean
  org_id?: string | null
}

export interface ClaimedAdminProject {
  id: string
  name: string
  org_id: string
  parent_project_id: string | null
}

export interface ClaimLegacyProjectResult {
  root: ClaimedAdminProject
  claimed: ClaimedAdminProject[]
  warnings: string[]
}

export interface EmailStatus {
  configured: boolean
  smtp_host: string
  smtp_port: number
  smtp_from: string
  smtp_user_set: boolean
  delivery_mode: string
}

export interface TestEmailPayload {
  to?: string
}

export interface TestEmailResult {
  ok: true
  to: string
}

/** Live lookup (SCU 05 L4): the org's state on the Admin page. The audit key
 *  is only ever set/not set; nothing secret comes back. */
export interface LiveFetchHost {
  id: string
  host: string
  /** ISO 3166-1 alpha-2 code. */
  country: string
  operator: string
  selected: boolean
}

export interface LiveFetchState {
  opted_in: boolean
  audit_key_set: boolean
  suspended: boolean
  org_enabled: boolean
  allowlist_version: string
  hosts: LiveFetchHost[]
  /** Stored ids the shipped list no longer has: shown, never dropped. */
  stale_host_ids: string[]
  hosts_revision: string
  caps: {
    max_requests: number | null
    max_bytes: number | null
    deployment_requests: number
    deployment_bytes: number
  }
  caps_revision: string
  can_suspend: boolean
}

export interface LiveFetchWriteResult {
  ok: true
  /** A switch-off commits even when its audit row fails, and says so. */
  audit_failed: boolean
}

export interface LiveFetchAuditRow {
  id: string
  created_at: string
  user_id: string | null
  host: string | null
  template_id: string | null
  hop: number | null
  decision: string
  reason: string | null
  switch_key: string | null
  status: number | null
  bytes_read: number | null
  detail: string | null
  allowlist_version: string | null
}

export interface LiveFetchAuditPage {
  rows: LiveFetchAuditRow[]
}

export interface LiveFetchAuditCursor {
  before: string
  before_id: string
}

export const adminApi = {
  listOrganizations: () =>
    client.get<AdminOrganization[]>('/admin/organizations').then(r => r.data),
  createOrganization: (name: string) =>
    client.post<AdminOrganization>('/admin/organizations', { name }).then(r => r.data),
  listUsers: () =>
    client.get<AdminUser[]>('/admin/users').then(r => r.data),
  createUser: (payload: CreateAdminUserPayload) =>
    client.post<CreatedAdminUser>('/admin/users', payload).then(r => r.data),
  resendSetPassword: (userId: string) =>
    client.post<ResendSetPasswordResult>(`/admin/users/${encodeURIComponent(userId)}/resend-set-password`).then(r => r.data),
  revokeSetPassword: (userId: string) =>
    client.post<{ ok: true; revoked: number }>(`/admin/users/${encodeURIComponent(userId)}/revoke-set-password`).then(r => r.data),
  listLegacyProjects: () =>
    client.get<LegacyProjectRow[]>('/admin/legacy-projects').then(r => r.data),
  claimLegacyProject: (legacyName: string, payload: ClaimLegacyProjectPayload) =>
    client.post<ClaimLegacyProjectResult>(
      `/admin/legacy-projects/${encodeURIComponent(legacyName)}/claim`,
      payload,
    ).then(r => r.data),
  getEmailStatus: () =>
    client.get<EmailStatus>('/admin/email/status').then(r => r.data),
  sendTestEmail: (payload: TestEmailPayload) =>
    client.post<TestEmailResult>('/admin/email/test', payload).then(r => r.data),
  getLiveFetch: () =>
    client.get<LiveFetchState>('/admin/live-fetch', { skipErrorToast: true }).then(r => r.data),
  setLiveFetchEnabled: (enabled: boolean) =>
    client.put<LiveFetchWriteResult>('/admin/live-fetch/enabled', { enabled }, { skipErrorToast: true }).then(r => r.data),
  setLiveFetchSuspended: (suspended: boolean) =>
    client.put<LiveFetchWriteResult>('/admin/live-fetch/suspended', { suspended }, { skipErrorToast: true }).then(r => r.data),
  saveLiveFetchHosts: (hostIds: string[], revision: string) =>
    client.put<LiveFetchWriteResult>('/admin/live-fetch/hosts', { host_ids: hostIds, revision }, { skipErrorToast: true }).then(r => r.data),
  saveLiveFetchCaps: (maxRequests: number | null, maxBytes: number | null, revision: string) =>
    client.put<LiveFetchWriteResult>(
      '/admin/live-fetch/caps',
      { max_requests: maxRequests, max_bytes: maxBytes, revision },
      { skipErrorToast: true },
    ).then(r => r.data),
  getLiveFetchAudit: (cursor?: LiveFetchAuditCursor, limit = 50) =>
    client.get<LiveFetchAuditPage>('/admin/live-fetch/audit', {
      params: { limit, ...(cursor ?? {}) },
      skipErrorToast: true,
    }).then(r => r.data),
}
