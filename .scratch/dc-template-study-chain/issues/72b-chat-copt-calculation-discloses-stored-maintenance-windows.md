<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 72b Chat COPT calculation discloses stored maintenance windows and common-cause groups

Status: ready-for-agent
Model tier: opus
Review: GK A + GK B
Blocked by: none
Size: M
Source: split from issue 72 PR 2d (GK B (102) found the first attempt changed the COPT run identity)
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only.

## What

The chat `copt_calculations` source (`harness/copt_calculations.py`) convolves `ctx.network` and says nothing when the project of that `ctx` stores maintenance windows or common-cause groups, which `/copt` discloses in its assumptions rows. A first attempt put the note in the calculation's `raw`; the assurance record digests `raw` (`records.digest` → `source_sha256`, `run_key`), so saving windows changed the run identity. A disclosure never enters a digest (GK A (56) G1).

## Acceptance

- The chat COPT answer carries the same not-modelled rows as `/copt` for the same project (with groups, with windows, with neither), read from `getattr(ctx, "storage_dir", None)`, never the active context's.
- A test that saves windows between two `scoped_source` calls and asserts equal `source_sha256` and `run_key`, with the note still reaching `notes()`.
- Every stored digest and replay (`assurance_recovery`, `assurance_conversation` freeze) is byte-equal with no file stored.
- Needs a disclosure channel outside the digested raw; the design goes to GK A and GK B first.
