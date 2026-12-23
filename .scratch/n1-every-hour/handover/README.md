<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Handover, 2026-12-23 07:00Z: E9-01 part 2, CAP-RESERVE-1/2, E4-11

The machine was given back on the coordinator's ask. Everything unpushed is on side branches (`...-wip`), never on a PR branch.

## #3216 (E9-01 part 2), head ad494dc3
- OKs at that head: UX, Security, second pass (18). GK GridSpine (12) has no asks; the final OK waits for the figures.
- `claude/every-hour-n1-purchases-wip` = that head + one commit with four tests the second pass asked for. Push it with the merge of #3125 and #3172 (both must land first).
- Nine templates on master d4230c35: done, no purchase, cost, check or verdict changed (`nine-templates-after.json`; table in the PR text). `eh_ipp_hybrid` "before" was not repeated on that master.
- OPEN: full-year timing on a quiet machine: `year.py n1 4`, `invest 4`, `n1 1`, `invest 1`, `ipp.py`. They read run directories made by `sites.py`, which are gone: solve the templates first (`.scratch/integrated-design/grid-checks-4/solve9.py`). First figure, busy machine: eh_ipp_hybrid, 8,760 hours, 5 outages, one process: N-1 3,092 s, purchases 1,368 s.
- Page test "keeps reading while the backend cannot be reached" takes 5.9 s against its 5 s limit here, with and without the change.

## CAP-RESERVE-1 + MILP-FRESH-2: `claude/cap-reserve-preliminary-cost-wip` (on #3216, no PR yet)
- GK GridSpine GO. Done: reactive purchase without the 20 % margin; `band_distance` per direction, each hour against its own limit; marks "preliminary" and "incomplete" on the page, investment case, report, workbook, chat; `summary["finished"]` (converged, delta_floor); hour lists cut to 20 ranges; release note.
- Tests: gridspine 102, backend 231 + 53 passed. Not run: the full prepush, page tests after the last text change, own review (mp-code-review). Two timing failures of page tests on the busy machine (`keeps reading ...`, `says it is running, at which stage`) are to be repeated.
- Then: PR, table of the nine templates (none buys reactive equipment, so none should change), number + SHA to session (6) (`claude/campus-joint-decides`; the later PR carries `reason` beside `preliminary`).
- No case was found where a bank fits on paper but fails the load flow; say so in the PR.

## CAP-RESERVE-2 (owner, 05:31Z): own PR after it, nothing written
- Default: distance to the reactive limit in the worst outage, named, no pass or fail, on the site WITH the bought equipment (today's N-1 screen has no purchases, so extra load flows). Setting "Judge the reactive limit during outages too", default off, next to the connection's reactive limits; on: pass or fail in every outage and the search buys what is needed. A change makes earlier results out of date; assistant and report name it. Plan to GK first, texts to UX.
- `outages-reactive.jsonl` (`outq.py`): worst distance per template, eight of nine, inverters' own reactive power left out. `eh_ipp_hybrid` is missing.

## E4-11, #3164, head 514666ed
- `claude/staged-goal-every-stage-wip` = that head + one commit (test example gets its plan length; it fixes the only red CI test). Push with the hand merge of #3111 and #3136: conflicts in `eh_review.py` (keep both sides) and `test_reliability_engine_revision.py`; drop `shoot-rare-outages.mjs`; ENGINE_REVISION = master + 1; changed expected values worked out anew. Then new OKs, CI, premerge.
- Part 2 (search loops judge every period) starts when #3170 has its new head.
