# E1-36: extra tests for `window_state.py`, work in progress

The three new tests in `tests/test_window_state.py` catch 10 small faults that the tests of #3482 let through. Not for merging as it stands: they go into a small test-only PR later.

Three faults about exact ties still get through. What reading the code says, not yet tested:

- Line 89, `p >=` to `p >`: matters for a unit of size 0 without output, which now counts as on; check whether that is right.
- Line 216, `ago <= back` to `ago < back`: seems to have no effect, since a move exactly `back` hours ago has already met every minimum time.
- Line 255, `module > 0` to `module >= 0`: the code looks right, but no test covers a unit with a size to choose, a minimum down time and no modules in a later window.
