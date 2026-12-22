<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Issue 10 hand-off, 2026-12-22 (second)

PR #3077, branch `claude/gridspine-coherence-10-batteries-links`. Remove this file before the merge.

## State

- The five faults of the first hand-off and the later review's code findings are fixed; issue 10's Comments say how, with ruling B and its conditions. The last full prepush pass was on 85272b61.
- UX (60) gave NOT OK on 85272b61 with five fixes (https://github.com/MLHaoChang/pypsa-eur/pull/3077#issuecomment-7941778950). All five are built in the last commit: `source_unchecked` field shown first in `text-warn`, refusal stored as `str(exc)`, stage label, curly quotes, one sentence per element with five named at most.
- Run on that commit's code, all passing: `tests/gridspine/test_network_source_balance.py` (in parts), backend `test_gridspine_network_source.py` (13), `GridspinePanel.test.tsx` (49), `tsc`. Not run: prepush, `test_network_source.py`, `test_study_status.py`, `test_run_freshness.py`, `test_year_study_resume.py`.
- No OK exists from any reviewer.

## To do

1. Shots: `reused-light.small.png` is still the old one. The other three are retaken and cropped. Rig: `repro/10/shots-rig/` (`setup.py` seeds `PYPSAGUI_APP_DATA_DIR` and `PYPSAGUI_PROJECTS_ROOT`; then the API on :8010 and Vite on :5180 with `.scratch/site-commercial-ux/shots/k7a-rig/vite.shots-8010.config.ts` copied into `pypsa-gui/frontend`, removed after; `shoot.mjs` needs `PWFILE`, `OUT`, `NODE_PATH`). It ran out of its 85 s before the fourth shot.
2. "(not solved yet)", asked by UX: the Project list reads `objective` from a project's `metadata.json` (`routers/projects.py`), and the first rig wrote none, so it is a test artefact by reading the code. The rig now writes it; the list was not looked at again. Tell UX.
3. Collect the asks of the other reviewers, then run prepush and push once.
4. Mutants, run on 85272b61 with `test_network_source_balance.py`, stopped partway: `pypsa_nodal.py` 14 of 91 (one survivor, the single-load wording in `_load_names`, killed by the backend growth test), `year_study.py` 6 of 37 (none). Run them again on the final code (about 45 s each) and put the survivors in the PR body.
5. PR body: the mutants line, and the claims about the refusal text (`ContractError("...")` is gone for the dispatch stage). The shots are named there by path, because links to them come back wrapped in backticks.
6. Seen in the refusal shot, not looked into: "Ingest" reads RUNNING on a failed study.

## Reviewers

GK `session_01G7qCukN2VXGRNxourjRgs6`, UX (60) `session_01G7qCukjttFaB8nNhbF5H8w`, second pass `session_01G7qCunzYF87BangyRFgVtC`, security `session_01G7qCuie9J3WcVfaYdG4GyB`. When all are current on one head and CI is green: `ready for batch <sha>` to the merge lead `session_01G7qCuiejXLJ1vjkHp5zzjq`. GridSpine 01 edits `dispatch_from_network` too: the first ready merges first.
