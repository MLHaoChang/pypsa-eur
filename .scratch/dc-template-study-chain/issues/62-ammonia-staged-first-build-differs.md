<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 62 First eh_ammonia_staged build in a process differs from later builds

Status: needs-triage; not confirmed (checked 2026-12-30): Building the staged ammonia example twice now gave identical results, but no cause was ever named and no test checks it, so it cannot be called fixed.
Review: GK A
Size: S
Source: follow-up from issue 03 (fuel-cell candidate), pre-existing on master 95c83b2d
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only.

## What

Building the `eh_ammonia_staged` template twice in one Python process gives a different first result from the later ones, so some module-level state (a cache or a mutated shared default) leaks into the build. Seen while regenerating results for issue 03; not caused by it.

## Acceptance

- The cause is named (which shared object the first build changes).
- Two consecutive builds in one process give byte-equal template output; a test builds twice and compares.
