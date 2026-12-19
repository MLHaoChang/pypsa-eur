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
