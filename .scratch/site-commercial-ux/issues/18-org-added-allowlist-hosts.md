<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 18 Live fetch: let an org add its own allowlist hosts

Status: needs-triage
Blocked by: 05 L4 (the fetch core and tool, PR4b and PR4c)
Source: GK B (103) on the L4 security plan (#2874), §13 decision 2.
Model: opus. Review: GK B, plus its own dedicated security review.

## Problem

The design (`.scratch/project-workflow/library-and-live-lookup.md` §3.6) has the host allowlist "admin-managed per org". L4 is narrower (`.scratch/site-commercial-ux/l4-live-fetch-security-plan.md` §3): an org admin may enable a subset of the shipped, code-reviewed list, and cannot add a host. An org-added host widens what every member's chat can reach, so it needs its own security review before it is built.

## What a plan must answer before a build GO

- Who may add a host (org admin, super-admin approval, or both), and how an addition is reviewed and audited.
- Which L4 controls apply unchanged (exact host, HTTPS, port 443, all-global resolve, pinned connect, redirects re-checked, bounds, audit, budgets, kill switches) and which new ones an org host needs (path prefixes, content types, a cap on added hosts).
- How an added host is removed, and what happens to items already fetched from it.
- Tests: the whole L4 adversarial matrix against an org-added host, plus a non-admin add refused and audited.
