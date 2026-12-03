<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# CI flake in test_tenancy_api and an unverified fragment check

Status: done
Model: claude-sonnet-5-5
Review: GK B
Blocked by: none
Size: S
Type: task
Source: AA 09 and retro-frag hand-offs (filed 2026-11-28 from the coordinator's follow-up lists)

## What is left

- Flake: `test_tenancy_api::test_admin_create_user_survives_email_failure` (shared in-memory SQLite race).
- There is no macOS `.app` freeze, so `check_fragments` is unverified on that layout (retro-frag-1).

## Comments

## Done

- Flake: the test's DB read ran on the shared StaticPool connection while the request's `get_db` session was still closing in a worker thread. It did not reproduce locally in 60 serial runs. The `auth_session_local` fixture now counts the sessions it makes and offers `settle()`; the test calls it before reading back, with every assertion unchanged. Passes 20x under `scripts/coord/pytest_shuffle.py`.
- Fragments: `test_tool_fragments.py` now runs `check_fragments` on `.app`-shaped trees (`Contents/Frameworks` and `Contents/Resources`), passing and missing-fragment cases. CI has no macOS freeze, so these trees are synthetic, built from the documented PyInstaller BUNDLE layout; a real `.app` is still unverified until a macOS build runs `check_bundle.py`.
- Follow-up found on PR #2268's CI: `test_lc19_queue_retry_journey::test_oj34_queue_follow_retry_cancel` timed out after `test_nonblocking_queue_family_d_c1` on the same worker. That file raises `MAX_CONCURRENT_SOLVES` to 2, `_ensure_dispatcher_locked` only tops the pool up, and two dispatchers pop concurrently, so "Gas 70" took the only slot before "Load 150". Fixed in `reset_for_tests` (retire surplus dispatchers), with a regression test, in its own PR.
