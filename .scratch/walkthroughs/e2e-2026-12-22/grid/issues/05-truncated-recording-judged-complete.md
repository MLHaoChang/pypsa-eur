# A truncated EMT or PSS/E recording is judged as a complete one

Status: done (#3061); merged 2026-12-22, checked against master 2026-12-30
Severity: major
Review: GK A
Area: grid (e2e walkthrough 2026-12-22)

## Evidence

subagent, script in `repro/gridcode/a_truncated.py`; not re-run by the walking session

## What is wrong

`gridspine/readback/pack.py::_judge_one` never compares the end of the record with the case's `t_end_s`. Battery end 1.5 s, record stops at 0.40 s: a plant that trips at 0.5 s reads PASS (full record: FAIL); a good plant reads FAIL (full record: PASS).

## Fix

Planned for this PR (GK A: item 2 goes in). Reproduce red-first on judge_pack. GO text under issue 04.

## Comments

Builder, 2026-12-22: Reproduced on master f11b1555 before the fix. The tripping plant cut at 0.40 s read PASS (full record: FAIL) and the good plant cut there read FAIL (full record: PASS); both now read unknown. The battery states no solver step (DELT), so the bound is one median step of the record itself.
