<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E4-16 — The outage sweep prices lost production on the dispatch of its last outage, not on the plan

Status: done (branch claude/sweep-counts-what-was-built)
Rank: A
Area: E4

Paths are under `pypsa-gui/backend/services/adequacy/` unless they start elsewhere.

**What is wrong.** After the last outage the sweep skips the closing base solve. Lost tonnes are then read from a network that still holds the last outage's dispatch.

**Reproduction.** `repro/e4c/e4c_process_sweep.py`: two process units of 2.5 t/h, each behind its own transformer (outage rate 1 %, 24 h repair), delivery 5 t/h at 800 EUR/t.

| Transformer | App's sweep | On the solved plan | By hand and by dispatch |
|---|---|---|---|
| 1 | **438 t, 350,400 EUR a year** | 219 t, 175,200 EUR | 219 t |
| 2 (swept last) | 219 t | 219 t | 219 t |

**Who sees it.** `GET /results/fmea_sweep` and the assistant reading it. The page does not show these fields. The report's N-1 line uses the solved plan and is right, so the two disagree. Not hit on the shipped ammonia and concentrator templates: none of the links the sweep takes there cuts off a unit.

**Line at fault.** `sweep.py` `_process_loss_rows`: `if restored is False`. Every app caller passes `restore_base=False` (`fmea_sweep_runner.py:121`, `eh_study.py:1108`), for which `restored` is None.

**Fix.** Take the base dispatch once, after the sweep's own base solve and before the first outage, and price from that. (As built, the closing solve no longer matters, so there is no "not restored" case left.)

**Test.** The table above with `restore_base=False`; the order of the links does not matter.
