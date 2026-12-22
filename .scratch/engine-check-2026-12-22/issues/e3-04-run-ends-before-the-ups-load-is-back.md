<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# The islanding run ends before the UPS load is back

Status: ready-for-agent
Rank: A
Area: E3, control design and dynamics

The settled frequency is the last sample of a 20 s run. When a UPS returns its load more slowly than that, the check judges an island that still lacks part of its load.

12 MW import lost, 11 MW of IT load on the UPS, genset 10 MW at 5 MW, battery 10 MW:

| Walk-in | Run | Settles at | Verdict |
|---|---|---|---|
| 60 s | 20 s (as shipped) | 49.53 Hz | pass |
| 60 s | 120 s | 48.60 Hz | fail |

By hand: the genset stops at 10 MW, the battery gives the other 7 MW at 5 MW/Hz, so 1.40 Hz below 50 Hz. The templates use 15 s, which fits in the run; a walk-in the user sets above 20 s is accepted without a message.

Line: `gridspine/static/frequency.py`, `metrics` (`qss`), `campus_frequency_study` (`t_end=20.0`).
Fix: run until every UPS is back and the frequency is steady, as E4 does (`_block_run`); a run that has not settled reads "not checked". Test: the 60 s row.

Reproduce: `PYTHONPATH=.:pypsa-gui/backend python .scratch/engine-check-2026-12-22/harness/e3_findings.py` (section e3-04).
