# A recording with a gap inside it is judged as a complete one

Status: needs-triage
Severity: major
Review: GK A (the allowed gap needs a ruling)
Area: grid (found in the second pass on PR #3061; older than that PR)

## What is wrong

`gridspine/readback/pack.py::_truncated` (issue 05) compares only the last sample with the case's `t_end_s`. A record with a hole inside it still reads PASS, with `stays_connected` "connected throughout". On the fixtures of `tests/gridspine/test_pack_contract2.py` (case end 1.5 s):

- samples to 0.4 s, then a single one at 1.5 s;
- no samples between 0.5 and 0.9 s, where the plant was off and came back;
- samples to 0.4 s and a single last one, on a P step.

## Fix

A PASS that rests on a stretch without samples becomes unknown and names the stretch; a violation the record shows stays FAIL, as in issue 05.

Question for GK A: how long may a gap be? A solver with a variable step writes uneven samples in a sound record, so a multiple of the median step can refuse good files. A fixed time tied to the check (for example a share of the shortest limit the case is judged on) does not have that problem.
