<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# The island frequency check misses hours that fail

Status: done in this branch, see Result
Rank: A
Area: E3, control design and dynamics

The load step (E2), the unit trip (E3) and the PV loss (E5) are judged only at the island's critical hours: the 3 worst per criterion. No criterion ranks the largest unit that can trip, the PV that can be lost, or a battery that trips while it charges. A plan whose chosen hours pass reads as a pass.

Measured on #3124's engine (ac98fd6f), the shipped examples:

| Template | Hours in the plan | Failing results shown | Failing results over every hour |
|---|---|---|---|
| `eh_microgrid` | 168 | 4 | 18 |
| `eh_microgrid_staged` | 504 | 1 | 48 |

Master chooses its hours the same way.

## Result

Before (critical hours) and after (every hour), each template on its own plan:

| Template | Hours judged before | Failing hours before | Hours judged after | Failing hours after | Not judged after |
|---|---|---|---|---|---|
| `eh_microgrid` | 10 | 3 | 168 of 168 | 16 | 0 |
| `eh_microgrid_staged` | 33 | 1 | 504 of 504 | 48 | 0 |
| `eh_datacenter` | 9 | 0 | 168 of 168 | 0 | 0 |
| `eh_datacenter_staged` | 36 | 36 | 504 of 504 | 504 | 0 |
| `eh_h2_hub` | 15 | 7 | see the note | 69 | 109 without a viable island load flow |

`eh_datacenter_staged` fails the start of a dead island (E4) and the bridging energy in every hour, as before. In `eh_h2_hub`, 10 of the 109 hours without a load flow fail an event all the same.

## Why

Who sees it: the events table, the failing hours, the verdict, the cuts, the recommended battery settings.
Lines: `gridspine/ranking/campus.py`, `island_metrics` and `select_campus_hours`; `gridspine/drivers/campus_study.py`, `island_frequency_campus`.

Decided (the owner reads it on 2026-12-23): judge every hour.

1. Hours with identical inputs may be judged once. No hour is left out by an estimate without a proof that it cannot fail.
2. If time forces a limit, the verdict says "x of y hours judged" and is not a pass.
3. The time is measured on both microgrids and on 8,760 hours. First figure: 1.6 s per hour on one core of a busy machine, about half of it for the reruns at other current limits, which do not count in the verdict.

## Other checks that read only the critical hours

Listed, not fixed. "Can miss" means that no criterion ranks what the check judges.

| Check (`campus_study.py`) | Hours | Can miss a failing hour? |
|---|---|---|
| Island load flow, voltages and loading (`island_static_campus`) | island critical | Yes. No criterion ranks the reactive need, or a branch or transformer in the island; load and renewable share only point towards it. |
| Island fault levels, relays, earthing (`island_static_campus`) | island critical | Yes. Nothing ranks the fault level or the number of running genset units. |
| Islanding step E1 (`e1_every_hour`) | every hour | No. |
| Bridge energy of the grid formers and the UPSs | island critical | Yes. The stored energy is ranked as a sum, so one empty battery beside a full one is not found. |
| Planned islanding E6, black start E4 | island critical | E6 yes, on its ramp. E4 reads the installed units and the pickup blocks, not yet checked further. |
| Load flow, transformer size, cable loading (`size_campus`) | critical | Transformers: ranked by lossless MW, so a peak in reactive power is missed. Cables: no criterion of their own. |
| Reactive band and compensation (`size_campus`, `_filter_balance`) | critical | Yes. No criterion ranks the reactive need. |
| Investment re-check with N-1 (`invest_campus`) | critical | Yes, for the same quantities. |
| Voltage control droop, intact and N-1 (`voltage_control_campus`) | critical | Yes. Nothing ranks the voltage. |
| Grid-connected fault levels (`size_campus`) | per period, all installed units | Not for the largest level. |
| PSS/E and PowerFactory exports | island critical | Not a check; the export covers only those hours. |

Read from the code, not measured.
