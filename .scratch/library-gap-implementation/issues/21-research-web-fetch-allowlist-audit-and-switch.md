<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# LG-21: Research web_fetch has no host allowlist, audit row or runtime kill switch

Status: ready-for-agent
Type: implementation
Priority: P2
Group: Shared
Blocked by: none
Model tier: opus
Size: M
Gated: yes (security)
Review: GK B (security)
Baseline: found by LG-19 on master `587994d1`.

## Gap (C8, from LG-19)

`pypsa-gui/backend/harness/providers/research.py` lets the vendor's server tools search and fetch the open web in a study run.

- **Allowlist missing.** `server_tools` (`research.py:69-86`) sends no `allowed_domains` or `blocked_domains`; any URL the model picks can be fetched. Only per-call `max_uses` 3/3 and `max_content_tokens` 20000 bound it (`:35`).
- **Audit missing.** `FetchedSource` (`:89-104`) and the `runner/frame` events (`harness/research.py:337`) are not an append-only, org-scoped decision log with host, refusal and bytes.
- **Runtime kill switch missing.** Only the per-run envelope flag (`harness/research.py:160-167`, `harness/send_reservation.py:362`) and the cap stop it; no deployment or org switch.

- **Default-on in the shipped profile.** The envelope default is off (`services/run_envelope.py:329`), but `eh_site` proposes `research.allowed=True` with a EUR 2 cap (`services/run_profiles.py:516`), so granting its envelope turns open-web research on. The grant is the only control.
- **Existing stops are coarse.** `PYPSA_GUI_HARNESS_RUNNER` (`runner.py:1341`) is a startup-only off for all runs; per run, `run_stop` revokes the envelope.

Present and not part of this gap: cost caps, fetched pages fenced as untrusted data, research reachable only inside a granted study run (`runner.py:1016-1031`).

## Proposed scope (a plan first, to GK B)

Pass the vendor's domain filter from a shipped exact-host list (reuse `services/library/live_fetch_policy.py` `Allowlist` where it fits, or a research-specific list reviewed the same way); add a deployment and org switch read at each send; write an audit row per research send (hosts returned, count, cap). Tests: a request body carries the filter; a switch off sends no request; an audit row per refusal.

## Acceptance

- The request body of every research send names only allowlisted domains.
- With the switch off, no provider request is made, and the refusal is audited.
- Fence and cap tests stay as they are.
