# PSS/E RAW grid source impedance is hard-coded

Status: needs-triage
Severity: major
Area: data-centre template, Expert mode (e2e-2026-12-22)
Evidence: code review (reproduced by script), and seen in the RAW file the walk exported

## What happened

The grid source is written with ZX 0.15 on 100 MVA (667 MVA) while the campus has 250 MVA. The same pack's SEQ file has 0.398 (251 MVA).

## Cause and suggested fix

`gridspine/handoff/raw_writer.py:505`. PSS/E and PowerFactory writers: check open PRs #3038 and #3039 (same folder) first. About 15 lines. Repro: repro/rev-b/r1_exports.py
