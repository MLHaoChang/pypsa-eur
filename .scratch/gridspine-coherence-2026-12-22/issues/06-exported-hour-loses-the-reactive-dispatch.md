<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 06 PSS/E and PowerFactory hour cases lose the study's reactive dispatch

Status: ready-for-agent; partly done (#3386), checked 2026-12-30; left: A STATCOM is still written to the PSS/E file with its full rating as the Q limits and a 1.0 pu voltage setpoint, so PSS/E moves its Q away from the study's figure for that hour.
Size: M
Review: GK A
Source: GridSpine coherence review 2026-12-22, master f11b1555
Evidence: CONFIRMED, re-run by the review: `repro/D/t9_vector.py`, `t11_statcom.py`
Related: Start after #3038 and #3039 merge

## What

`apply_hour` sets every unit's Q to 0, and the writers never apply `ReactiveResult.setpoints` (unit Q, bank steps, taps). A STATCOM gets Q limits and a 1.0 pu setpoint in RAW, so PSS/E regulates with it, but sits at Q 0 in DGS and `lf_bus.csv`. Reactive power at the connection for one hour: study 8.13, DGS 11.53, RAW 7.34 Mvar (RAW solved in pandapower with Q limits on).

## Fix and acceptance

Pass the study's setpoints for that hour to every writer, and state in the manifest which were applied.

- [ ] Study, RAW and DGS agree on Q at the connection within the load-flow tolerance, with and without a STATCOM
- [ ] A pack from a run with no reactive result says so

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/` or `.scratch/`.

`gridspine/static/campus_flow.py:169`, `handoff/campus_bundle.py:408`, `drivers/campus_study.py:2615`, `handoff/raw_writer.py:524-538`
