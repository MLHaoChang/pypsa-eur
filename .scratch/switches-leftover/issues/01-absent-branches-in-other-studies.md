# The other studies list switch positions without the branches that are not built yet

Status: ready-for-agent

The harmonic impedance scan (#3617) counts a transformer or cable that is not built in a period as out for
the interlocks already: `positions_with_one_out(campus, most, absent=...)`, handed on by
`static/switches.study_positions` and `in_position`. A position that an interlock allows only because that
branch is missing is then listed once, with nothing further out.

The other callers do not pass `absent` yet and so list the positions of the campus with every branch built:

- `static/campus_sc.fault_positions` (fault levels per switch position),
- the load flow and N-1 over switch positions, when they come (parts 5c to 5f of `open-parts.md`).

So for a campus with build years and switches, the same period can have a position in the harmonic scan that
the fault-level study lists only as "with that branch out", and that no load flow has checked.

To do: each of these callers passes `sorted(branch_years.not_there(campus))`, with a test like
`test_a_branch_not_built_yet_counts_as_out_for_the_interlocks` in `tests/gridspine/test_switches_harmonics.py`.
GK GridSpine's condition (2026-12-31): the same state must have the same positions in every study.
