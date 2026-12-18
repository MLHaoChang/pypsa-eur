<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# accounts-onboarding 02 mutants (target tests/test_tenancy_api.py), 2026-12-01

`scripts/coord/mutants.py`, run in a separate worktree:
- routers/admin.py: 7/7 killed.
- services/email_service.py: 1/1 killed.
- services/auth_service.py: 3/4 killed.

Hand-applied mutants on `live_password_token_expires_at`, which GK B (78) asked for:
- Drop the `user_id` filter: killed by test_the_shown_expiry_is_the_new_links_own_not_a_decoys.
- Drop the `purpose` filter: killed by the same test.
- Drop the `used_at IS NULL` filter: killed by the same test.

Equivalent:
- `order_by(expires_at.desc())` → `asc()`. `issue_password_token` marks every earlier unused token of that user and purpose as used before it adds the new one, so at most one row matches and the order picks nothing.
- auth_service `User.id == user_id` → `!=` in `issue_password_token`. This is the existing `select … with_for_update()` row lock. Its result is never read, and on SQLite it renders as no lock, so no test on the SQLite suite can see it.
