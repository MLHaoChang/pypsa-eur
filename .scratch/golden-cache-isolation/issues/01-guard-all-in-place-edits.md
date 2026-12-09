# 01: Guard the cached golden networks against any in-place edit

Status: needs-triage

## Problem

`tests/golden/site_fixture.py` caches each solved golden network once per test
process (`site_case_option`, `_SOLVED`). Every test in that process shares the
cached object. With `-n auto --dist loadfile`, which files share a worker changes
from run to run. So when a test edits a cached network in place, a later file in
the same worker fails, and the failure comes and goes.

PR #2463 fixed one such leak: a billing test set `snapshot_weightings` to 2.0, and
the golden S5 test then refused a 17,520 h year. The guard that PR added checks only
`snapshot_weightings` on each cache hit. Another in-place edit (for example
`links_t.p0`, `generators.p_nom_opt`, a component table, or the
`model.solver_model = None` detach) would still leak and give no error.

## Ask

Make the cache catch, or prevent, every in-place edit of a cached network.
Options to weigh:

- Hand out `n.copy()` from `site_case_option` / `solve_site_option` every time.
  This is the simplest, but costs a copy per call. Some callers may rely on
  identity, so check them.
- Keep a fingerprint of the static and time-varying tables taken when the network
  is cached, and compare it on each hit. This generalises the current guard;
  check its cost on the 8760 h networks.
- Leave the fixture as it is and enforce `tests.u2_targets.golden_copy` for any
  test that edits the network.

## Acceptance

- Editing any component table or `*_t` series of a cached network in place makes
  the next reader fail with a message naming the cause, or can no longer happen.
- The 26 test files that use the cache still pass when run together in one
  process.
