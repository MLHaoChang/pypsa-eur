<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 23 (DC 12 follow-up) The island sidecar lock is held without bound across a short-circuit rerun

Status: needs-triage
Model: claude-opus-5-5
Review: GK B
Blocked by: none
Size: S
Source: DC 12b-3, GK B (96) review of #2685 (issue 12 ## Comments)
Severity: minor

## Problem

`control_strategy.apply_lock` is a plain `threading.Lock`, acquired with no timeout. Inside it the
apply proposes again, and an uncached proposal runs R5's IEC 60909 short-circuit rerun on the campus
run, which can take a long time. A sidecar PUT or PATCH that takes the same lock then waits out the
whole rerun. In practice the route's `preview` warms the per-run rerun cache before the lock, so the
apply usually reuses it, but nothing guarantees that (the cache holds the last 8 runs).

## Acceptance criteria

- [ ] The rerun runs (or its cache is warmed) before the lock is taken, or the lock is acquired with a
      bounded wait that answers a busy 409.
- [ ] A test holds the lock across a slow rerun and shows a concurrent sidecar write does not wait
      without bound.
