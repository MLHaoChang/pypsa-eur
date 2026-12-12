<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Sizing comparison freshness on the shared study basis

Status: needs-triage
Model: claude-opus-5-5
Review: GK A
Blocked by: none
Size: S
Type: task
Source: te 59 item 2, GK A (52) Q2 ruling (2026-12-12)

## What to build

The intent-comparison sizing run (routers/compare.py) keeps its own staleness check, `_sidecars_changed`, over the byte digests that `_snapshot_sidecars` returns. The other study runners now read freshness through `front_runner.study_basis` and `study_basis_changed` (te 59). Move sizing onto that basis, so a campus draft that keeps f_hz no longer reads stale (A1), and a missing or unreadable basis reads unknown, never fresh.

## Acceptance criteria

- [ ] Sizing records the `study_basis` of its snapshot, marked as the other runners mark theirs.
- [ ] Its staleness reads through `study_basis_changed`; records saved before the change keep today's answer.
- [ ] Tests: an island sidecar edit reads stale; a campus draft that keeps f_hz reads fresh; an invalid campus file reads unknown.
