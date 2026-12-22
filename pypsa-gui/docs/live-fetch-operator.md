<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Live fetch (L4): operator notes

Live fetch lets the assistant fetch a published tariff from an official host and propose its values (SCU 05 L4). The design is in `.scratch/site-commercial-ux/l4-live-fetch-security-plan.md`. The fetch core is `services/library/live_fetch*.py`. It ships with fixture hosts only (`*.test`), so it is inert until a reviewed PR adds real hosts.

It lands in slices. PR4b adds the switches, the allowlist, the URL and address rules and the audit. PR4b1 (`live_fetch.py`) adds the TLS, egress proxy and bounds settings described below. PR4b2 adds the per-org budgets. PR4c adds the chat tool and the admin routes. Until PR4c, nothing calls the fetch core.

## Turning it on and off

Live fetch runs only while all three keys are on. Each is re-read at every check point (K1–K6), so switching one off stops fetches in flight at the next chunk or hop.

| Key | Where | Default |
|---|---|---|
| Deployment opt-in | `PYPSA_GUI_LIVE_FETCH=1` in the server environment (exactly `1`) | off |
| Deployment kill switch | `live_fetch_settings.suspended` (super-admin, runtime, no restart) | not suspended |
| Org key | `organizations.live_fetch_enabled` (org admin, runtime) | off |

In an incident, use a kill switch, not the environment variable. In local mode (`PYPSAGUI_LOCAL_MODE`), the deployment keys alone gate it.

K1 also refuses in these cases:
- **The API runs as root** (uid 0).
- **The API holds `CAP_SYS_ADMIN` or `CAP_SYS_RESOURCE`.**
- **`/proc/self/status` is unreadable.**
- **The platform is not Linux or macOS.**

These cases bypass the parser child's `RLIMIT_NPROC`. Run the API as an unprivileged user without those capabilities. Issue 19 (`.scratch/site-commercial-ux/issues/19-live-parse-netns-seccomp.md`) tracks the network namespace and the seccomp filter the child does not have yet.

## The audit key

Every audit row and log line stores URLs with the query replaced by `?q=<HMAC-SHA256>`. Set the key with one of these:
- `PYPSA_GUI_LIVE_FETCH_AUDIT_KEY`: at least 32 characters, different from `SECRET_KEY`;
- `PYPSA_GUI_LIVE_FETCH_AUDIT_KEY_FILE`: a file holding the key.

Use the same key on every replica, so equal queries hash alike. A server deployment never generates this key: without it, K1 refuses (`audit_key_missing`). Only `PYPSAGUI_DEV` or `PYPSAGUI_LOCAL_MODE` creates a per-install key file in the app-data directory.

## TLS

Certificate verification is always on, against the certifi bundle. A deployment behind a TLS-inspecting egress proxy adds its CA with `PYPSA_GUI_LIVE_FETCH_CA_FILE`. Ambient `HTTP(S)_PROXY`, `NO_PROXY`, `SSL_CERT_FILE` and `.netrc` are ignored.

## Egress proxy

`PYPSA_GUI_LIVE_FETCH_PROXY=http://<host>:<port>` sends each request as `CONNECT <host>:443` through that proxy, with TLS end to end to the host. Proxy mode is opt-in only. The app resolves the host itself first and refuses unless every answer is a global address. When the proxy is unreachable or refuses, the fetch fails closed and never falls back to a direct connection. Only a plain `http://` proxy is supported: an `https://` proxy (TLS to the proxy), a proxy URL with credentials, a path or a query is refused before any lookup. The CONNECT reply must be a 2xx within the header limits below, with no bytes after it.

**In proxy mode, the final IP check is delegated to the proxy.** The proxy resolves the host again, so the app cannot pin the address it connects to. The proxy must itself refuse private, loopback, link-local and cloud-metadata ranges. Every audit row records `egress_mode`. In direct mode it also records the pinned address; in proxy mode, the app-resolved addresses and the proxy.

## Bounds

The server environment sets these, as `PYPSA_GUI_LIVE_FETCH_<NAME>`:

| Name | Default |
|---|---|
| `CONNECT_TIMEOUT` | 5 s |
| `READ_TIMEOUT` | 10 s |
| `DOC_WALL` | 30 s per document |
| `FETCH_WALL` | 90 s per fetch |
| `HEADER_BYTES` | 32 KB |
| `HEADER_FIELDS` | 100 |
| `DOC_BYTES` | 10 MB decoded |
| `FETCH_BYTES` | 25 MB |
| `ATTACHMENTS` | 5 |
| `REDIRECTS` | 3 |
| `CONCURRENCY` | 4 per process |

The model never sets them. Every value must be a positive finite number, `REDIRECTS` is at most 3, and `DOC_BYTES` is at most the parser's smallest input cap (10 MB); the fetch core refuses to start otherwise.

## Budgets and rate limits

The server environment sets these, as `PYPSA_GUI_LIVE_FETCH_BUDGET_<NAME>` (security plan §10):

| Name | Default | Scope |
|---|---|---|
| `TURN` | 1 fetch | a chat turn |
| `CHAT` | 10 fetches | a chat session |
| `ORG_REQUESTS` | 200 requests | an org, rolling 24 h (each hop and attachment counts) |
| `ORG_BYTES` | 250 MB decoded | an org, rolling 24 h |
| `HOST_INTERVAL` | 2 s | one request per host per interval, across the deployment |

The model never sets them, and the fetch core refuses to start on a value that is not a positive number (the four counts are whole numbers). An org can lower its own org caps (`live_fetch_org_budget`, through `PUT /api/admin/live-fetch/caps`) but never raise them above these. Every hop reserves one request and its byte cap before its socket opens, and afterwards releases the bytes it did not receive, a failed or cut hop included; its request always stays counted. A release counts only together with its reservation, so it never frees budget once the reservation has left the 24 h window. A refusal for the org's caps names when enough room frees for that hop. The use is stored in the append-only `live_fetch_usage` table, so it holds across workers and restarts. A refusal is `live_fetch_budget_exhausted` or, for the host rate, `live_fetch_rate_limited`; it names the budget and when it resets, and writes an audit row. If the budget state cannot be read, the fetch is refused.

## Append-only tables and retention

Migration 0018 adds database triggers: `live_fetch_audit` refuses every `UPDATE` and `DELETE` (and `TRUNCATE` on Postgres); `live_fetch_usage` refuses every `UPDATE`, and any `DELETE` but of an org or host row older than 48 h. The budget prunes those itself, an hour past the 48 h so a lock wait or a small clock skew never meets the guard; chat and turn rows are a lifetime count and stay. The triggers come only from the migration: a database built with `create_all` (some tools and the test suite) has the tables without the guard, so build a deployment's database with `alembic upgrade head`. Nothing prunes the audit table. Retention pruning of `live_fetch_audit` is an explicit operator step: in a maintenance window, as the database owner, drop the trigger (`live_fetch_audit_no_delete` on SQLite, `live_fetch_audit_append_only` on Postgres), delete the rows past the deployment's audit retention, and re-create the trigger from migration 0018. On Postgres a separate application role without `TRIGGER` and ownership rights keeps the app itself from doing this.

The triggers do not stop the role that owns the tables, which can drop or disable them. Before turning live fetch on for a hosted deployment, run the API under a separate database role: the owner role runs the migrations, and the API role gets only `INSERT` and `SELECT` on `live_fetch_audit` (and `INSERT`, `SELECT` and the pruning `DELETE` on `live_fetch_usage`). Also run migration 0018 once on Postgres before that enablement: CI has no Postgres.

Keep the API host's clock in step with the database's (NTP). The budget prunes an hour past the guard's 48 h, so a skew over an hour makes the prune meet the guard, and every reservation is then refused (it fails closed).

## The chat tool (PR4c1)

The assistant reaches the fetch core through one tool, `live_fetch_tariff` (`services/library/live_fetch_tool.py`):

- **Offer.** The tool is offered only while all three keys are on for the chat's project org. If any key is off, or a key cannot be read, it is not offered. A call made anyway is refused before any card, with `live_fetch_disabled` and an audit row.
- **Arguments.** The model gives a host id, a template id and typed params, or a link id. It never gives a URL.
- **Confirmation.** Every call shows a card in Expert and in Guided. The card names the host, the operator, the document path (with its query hashed) and the budget left "as of" a time. At approval, the server rebuilds the URL and refuses with `live_fetch_card_stale` if anything has changed since the card. That covers the host, template, params, link, allowlist version and URL hash.
- **Identity.** The org is the chat's project org, and the acting user must be one of its members. The turn is the user turn and the call is the loop's tool-call id; neither comes from the model.
- **Turn counter.** The turn id is the session id plus its count of user turns. If that count restarts at a value it has already used (a session reload, say), the turn budget refuses the reused id as already used. That can refuse a fetch wrongly, but it never opens one.
- **Local mode.** Local mode (desktop, no org) is always refused, because the budget is keyed on the org. The assistant uses the library default ("Live lookup isn't available here").
- **Links.** A page's links are checked against the allowlist and the org's enabled hosts. Only the ones that pass get a link id. A link id is held in memory, bound to the chat, user and org, used once, and lives 30 minutes. The store holds at most 100 ids per chat, 150 per user, 200 per org and 500 in all; past a cap, that chat's, user's or org's own oldest ids go first. Past the 500, the oldest id of the org holding the most goes, but only while that org holds more than 100; an org holding 100 or fewer never loses one to another org. If every org is at or under 100, the issuing org's own oldest goes, and an org with none gets no id for that link (it is left out of the result). Its URL is checked again when it is fetched. A link issued under one allowlist version is refused (`live_fetch_card_stale`, audited) once the version changes.
  - **Multi-worker deployments.** A link id issued by one API worker is unknown to the others, and to the same worker after a restart. On another worker the id is refused (`live_fetch_link_refused`) and the user fetches the page again. This fails closed.
- **What the model sees.** The tool returns only the sandboxed parser's checked output, inside the untrusted-data fence, never the document. Each document string is capped by the parser, and the whole result is capped at 40,000 characters. Nothing is applied to the project.
- **Parser isolation (issue 19).** The parser child has no netns or seccomp. This is accepted for local and single-tenant use only. Close issue 19 before turning live fetch on for a hosted multi-tenant deployment.
- **Failed budget release.** A failed release now writes an audit row (decision `aborted`, reason `live_fetch_budget_release_failed`) as well as a log line. It only over-counts the budget.

## Fetched values and the apply (PR4c3a)

- **Held values.** A fetch whose audit time is recorded keeps the parser's checked values on the server, under its `fetch_id`. `preview_commercial_document_values` and `apply_commercial_document_values` take `fetch_id` in place of `upload_id` (exactly one of the two; both or neither is `invalid_edit_value`). The number written is read again from the held quote, and it must equal the parser's value in the same tariff unit, or the call refuses (`live_fetch_values_disagree`). A value the parser read in ct/kWh has no commercial unit and cannot be applied.
- **Scope and lifetime.** The held values are in memory, per worker, bound to the chat, user, org and project of the fetch, and live 30 minutes from the fetch. Reads do not extend that. One fetch applies once: the values are taken at the write step and put back only if the save itself refuses. They are gone after a restart, after the apply, or on another worker of a multi-worker deployment. Every such miss, and an HTTP call outside a chat, reads as the one refusal `live_fetch_values_gone`; the user fetches the page again. The bounds are those of the link store (100 per chat, 150 per user, 200 per org, 500 in all, each org's first 100 safe), plus 50 values per fetch and 300 characters per quote.
- **The card's time.** `fetched_at` is the audit time of the fetch's last `allowed` row (the final host), not the tool's clock. If that row cannot be read, `fetched_at` is null and nothing is held, so the values cannot be applied. A SQLite database drops the time zone; the ledger writes UTC only, so a time without a zone is read as UTC.

## Admin routes (PR4c2)

An org admin manages live lookup on the Admin page through `/api/admin/live-fetch` (`routers/live_fetch_admin.py`). The routes are refused in local mode, every write needs the CSRF token, and each route acts on the admin's own org. No chat tool reaches them (`services/not_via_chat.d/`).

| Route | Who | What |
|---|---|---|
| `GET /api/admin/live-fetch` | org admin | the three keys (the audit key only as set or not set), the shipped hosts with the org's choice, the caps, and a revision for hosts and caps |
| `PUT /api/admin/live-fetch/enabled` | org admin | the org key |
| `PUT /api/admin/live-fetch/suspended` | super-admin | the deployment kill switch, for every org |
| `PUT /api/admin/live-fetch/hosts` | org admin | the org's subset of the shipped hosts (at most 200 ids) |
| `PUT /api/admin/live-fetch/caps` | org admin | lower the org's daily requests and bytes; `null` means the deployment's cap |
| `GET /api/admin/live-fetch/audit` | org admin | the org's audit rows, newest first, `limit` 1–200, paged with `before` and `before_id` |

- **Audited.** Each change writes one audit row with decision `changed`, `switch_key` (`suspended`, `org_enabled`, `org_hosts` or `org_caps`), the actor and the old and new values, in the same transaction as the change. If that row cannot be written, nothing changes (`live_fetch_audit_failed`, 503).
- **Switching off always works.** Turning the org key off or suspending the deployment is committed first. If its audit row then fails, the switch stays off, the server logs an error naming the actor, org, switch and values, and the response says `audit_failed: true`.
- **Two admins.** The hosts and caps writes carry the revision from the read they were built on. If the settings changed since, the write is refused with `live_fetch_settings_moved` (409) and changes nothing.
- **No restart.** Every change takes effect at the fetch core's next check point, including a fetch whose card is already showing.
- **Stored host no longer shipped.** It stays listed (`stale_host_ids`) until the admin removes it; fetches refuse until then.

## Admin page (PR4c2b)

Admin console → **Live lookup** (`/admin/live-lookup`, `frontend/src/pages/admin/LiveFetchPage.tsx`) is the page over these routes.

- **Status.** Deployment opt-in, the audit key (set or not set) and the suspension, each with who can change it. The org switch can always be turned off; it cannot be turned on while the deployment is not opted in, is suspended or has no audit key, and says which.
- **Suspend.** Shown to a super-admin only. It asks first and lists every organization it stops.
- **Hosts.** The shipped hosts grouped by country, with the operator beside each. A stored id the list no longer has shows disabled under "No longer on the shipped list"; the next save drops it.
- **Daily budget.** Requests and data read (MiB), each beside the deployment's ceiling; an empty box means the ceiling.
- **Audit.** Newest first, decision and reason in words, 50 rows a page. The stored `detail` text is not shown yet.
- A write refused with `live_fetch_settings_moved` reloads the settings and says so.
