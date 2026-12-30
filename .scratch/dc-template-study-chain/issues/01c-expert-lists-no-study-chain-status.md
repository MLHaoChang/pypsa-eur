<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 01c Expert lists no study-chain status

Status: done (#2838); merged 2026-12-18, checked against master 2026-12-30
Review: UX
Blocked by: 01
Size: S

Guided's Readiness and run section lists one row per study step (`flow_service.study_chain_items`), but Expert's Issues panel skips sections whose `state` is null (`IssuesPanel.tsx`, readiness), so Expert shows less than Guided (UX #1193). Issue 37 (Expert study-chain workspace) is the natural home; until then the rows carry no Open links, since no Expert place lists them.

Done when Expert shows each step's status and freshness, in the same words as Guided.
