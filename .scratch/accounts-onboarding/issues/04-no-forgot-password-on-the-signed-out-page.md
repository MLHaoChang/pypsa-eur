<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 04 The signed-out login page has no "Forgot password?" link

Status: needs-triage
Review: GK B + UX
Blocked by: none
Size: S
Source: plan match 2026-12-22 (`.scratch/plan-match-2026-12-22/README.md`), checked on master f11b1555

## Problem

Signing out opens the static login page, which has no reset link. The reset form is only on the in-app login route. Issue 01 is marked done.

## Evidence

- pypsa-gui/frontend/src/auth/logoutRedirect.ts:11-15 sends the user to `/`
- pypsa-gui/frontend/public/login.html and index.html contain no "forgot"
- pypsa-gui/frontend/src/pages/auth/LoginPage.tsx:145-160 has the form

## User impact

A user who forgot their password cannot find the reset.

## Proposed fix

Link from the static page to the reset form.

## Acceptance criteria

- [ ] From the signed-out page, a user reaches the reset form in one click.
