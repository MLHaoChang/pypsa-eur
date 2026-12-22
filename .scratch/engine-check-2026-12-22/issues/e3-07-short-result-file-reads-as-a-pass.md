<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# A result file that stops early reads as a pass

Status: ready-for-agent
Rank: A
Area: E3, control design and dynamics

The read-back never compares the end of the recording with the case's planned end (`t_end_s`). A simulation that stopped early is judged on what it wrote.

| Case, planned to 1.5 s | Whole file | File cut short |
|---|---|---|
| Fault ride-through, plant trips at 0.9 s | fail | cut at 0.6 s: pass |
| Power step that runs away after 0.35 s | fail | cut at 0.35 s: pass |

Both go through `judge_pack`. The second passes a 0.2 s settling limit on 0.15 s of recording.

Who sees it: the judgment table of an EMT or PSS/E pack, and its pass count.
Line: `gridspine/readback/pack.py`, `_judge_one`.
Fix: a file that ends before `t_end_s` (less one sample) can still fail, but its passes read "unknown", naming both times. Test: the two rows.

Reproduce: `PYTHONPATH=.:pypsa-gui/backend python .scratch/engine-check-2026-12-22/harness/e3_findings.py` (section e3-07).
