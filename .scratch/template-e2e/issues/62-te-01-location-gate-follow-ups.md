<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Location gate follow-ups from te 01

Status: done
Type: task
Review: UX + GK B
Source: te 01 (2) hand-off (#2082, #2099) (filed 2026-11-28 from the coordinator's follow-up lists)

## What is left

- The real-app end-to-end walk was not run.
- The readiness line does not link to the Latitude/Longitude drawer (template-journeys gap 01 is expected-fail).
- A scratch network with no project directory is not gated.

## Comments

Triage 2026-12-01: unscoped: real-app walk, readiness link, scratch network gate.

**2026-12-08** Re-triage (coordinator): the agent scopes the three items.

- te 62 (2026-12-12): (1) the readiness line's blocker button reads "Set latitude and longitude ›" and opens the site coordinates (`openSiteAnchor`: Guided drawer, Expert horizon panel); template-journeys gap 01 is now a normal step. (2) `site_location.refusal` gates a scratch network (no project directory): only a placed bus locates it (`test_a_scratch_network_with_no_project_directory_is_gated`). (3) te 55 follow-up (UX 46, #2635): NotSolved's "Run the solve" and the Summary dispatch "Run the solve" are disabled on an unlocated project, with the `site_location.MESSAGE` words (the flow item's message) and the same link (`SiteLocationReason`); the te 55 journey step now asserts "disabled with reason + drawer link". Issue 79 is the same item. (4) Real-app walk: not run against the dev app in this session; the journey step (`template-journeys.mjs`) was only syntax-checked locally and runs in CI.
