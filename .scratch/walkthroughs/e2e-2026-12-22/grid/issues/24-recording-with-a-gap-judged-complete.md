# A recording with a gap inside it is judged as a complete one

Status: ready-for-agent
Severity: major
Review: GK A, high priority
Area: grid (found in the second pass on PR #3061; older than that PR)

## What is wrong

`gridspine/readback/pack.py::_truncated` (issue 05) compares only the last sample with the case's `t_end_s`. A record with a hole inside it still reads PASS, with `stays_connected` "connected throughout". On the fixtures of `tests/gridspine/test_pack_contract2.py` (case end 1.5 s):

- samples to 0.4 s, then a single one at 1.5 s;
- no samples between 0.5 and 0.9 s, where the plant was off and came back;
- samples to 0.4 s and a single last one, on a P step.

## Fix

As GK A (68) ruled, below.

## Comments

GK A (68), 2026-12-22, on PR #3061, verbatim:

File it, high priority. A gap is measured against what the check has to see, never against the median step, because a variable-step solver may take long steps when nothing happens. A pass needs samples dense enough, over the judged window, to resolve the shortest segment of the limit curve or the shortest time limit that check uses; otherwise the check is unknown and names the gap. A violation that was recorded stays FAIL. Say in this PR's body that gaps are not covered.
