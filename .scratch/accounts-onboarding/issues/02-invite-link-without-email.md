<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 02 Onboarding a colleague when the server cannot send email

Status: done
Model: claude-sonnet-5-5
Review: GK B + UX
Blocked by: none (01 done)
Size: M
Source: gap review 2026-11-21, walk W4.

## Problem

With no SMTP configured (the default for a desktop or self-hosted install), an invite creates the user and a set-password token. Nothing delivers the link, and the admin cannot see it. After 01 the admin is at least told the email failed, but the invitee still cannot get in.

## User-visible impact

Sharing a project needs a second account, so on an install without SMTP no project can be shared with anyone new.

## Question for the owner

How should an admin hand over the link when no email goes out?
1. **(Recommended) Show a one-time copyable link to the super-admin who sent the invite**, only when `email_sent` is false. The link expires as the token does, is shown once, and is never logged. `routers/admin.py` returns it only in that response. The admin pastes it into their own channel.
2. The admin sets a temporary password, which the user must change at first sign-in. Simple, but the admin knows the password.
3. No change: SMTP is required for multi-user installs, and Email settings says so before an invite is sent.

## Acceptance criteria (for option 1)

- [x] `POST /api/admin/users` with `email_sent: false` returns `set_password_link` (the name #1803 shipped) to a super-admin caller only. Tests: another caller, a sent email and the logs never carry it.
- [x] Users page shows the link once with a Copy button and its expiry.
- [x] End to end in the real app with no SMTP: invite, copy the link, open it in a fresh browser context, set a password, sign in, and open a project shared with the new user.

## Likely files

`pypsa-gui/backend/routers/admin.py` (~180–243), `pypsa-gui/backend/services/auth_service.py`, `pypsa-gui/frontend/src/pages/admin/UsersPage.tsx`.

## Comments

Triage 2026-12-01: Owner decision TRIAGE-1201: a one-time copyable link, super-admin only.

- 2026-11-23 status sweep: landed in #1803 (e4585d74): truthful invite toast with copyable link, token pages open when signed out. Remains: POST returning set_password_url to a super-admin when email_sent is false.
- 2026-12-01 accounts-onboarding 02: the link goes to super-admins only, with `set_password_expires_at`. Resend with email down hands a super-admin a fresh link, and the old one dies. New `POST /api/admin/users/{id}/revoke-set-password`. In SMTP mode the email outbox no longer keeps a copy of the link. Tests: `test_tenancy_api.py` (reuse, expiry, wrong tenant, org admin and member refusal, logs) and `UsersPage.test.tsx`. Walked end to end in the real app with no SMTP: invite, then copy the link, then set the password in a fresh context, sign in, and list and open a shared project. Reusing the link gets a 400.
