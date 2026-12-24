<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 09 The frontier script misses the walkthrough issues

Status: needs-triage
Review: none
Blocked by: none
Size: S
Source: plan match 2026-12-22 (`.scratch/plan-match-2026-12-22/README.md`), checked on master f11b1555

## Problem

`frontier.py` reads `.scratch/*/issues/*.md`. The walkthrough folders sit one level deeper, so their open issues never appear as ready work. It also skips a file whose name does not start with digits and one letter, such as `08d3-…`, `S5-…` and `UX-flow-…`.

## Evidence

- scripts/coord/frontier.py:151 (the glob) and :152 (the name pattern)

## User impact

139 walkthrough issues open before this review, 23 of them marked ready, and five others are left out of planning.

## Proposed fix

Also read `.scratch/walkthroughs/*/**/issues/*.md`.

## Acceptance criteria

- [ ] `frontier.py --stages` lists the walkthrough issues and every issue file whatever its name, or names the ones it skips.
