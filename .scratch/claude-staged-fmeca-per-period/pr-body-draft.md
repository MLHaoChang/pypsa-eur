<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

Part of gridspine-coherence issue 04 (`.scratch/gridspine-coherence-2026-12-22/issues/04-critical-load-availability-ignores-periods.md`). Slice 2 of 2; slice 1 is #3080.

## Changes proposed in this Pull Request

On a staged project the FMECA and the reliability block diagram counted retired and future units together. They now show the investment period with the lowest availability, and list every period with its own availability and single points of failure (owner decision STAGED-OUTAGE-1).

```text
GET /results/fmeca
├── period_rbds(n)                    one diagram per period
├── per period: common_cause.in_service, windows_in_service
│   └── rows, single points of failure, truncated, capped, calendar block
├── worst period                      -> rows, rbd_rows, headline; "period"
└── "periods"                         -> panels, xlsx, results workbook, report, chat
GET/PUT common_cause, maintenance
└── naming_models(n)                  an element of any period may be named
```

A project without investment periods keeps its worksheet byte for byte (pinned against dicts recorded on master). The one change there: an asset marked inactive no longer counts, as in the mix and the RAM stage.

How the plan conditions are met:

- **Ruling B** Each entry in `periods` has its own single points of failure, `truncated` and `capped`. GK A2 (5) replaced one clause: a capped search finds every single point of failure and only misses larger cut sets, so none found reads "none". On a staged project a note beside it says that larger combinations may not all be listed. Single failures are walked before the cap, whatever a block's width; a brute-force test holds this.
- **S3** A capped search on a project without periods is pinned too. `period`, `periods`, `availability_basis`, `common_cause_counted` and `assumed_values` appear only on a staged project.
- **S8** A common-cause group with fewer than two members in service is named and not applied. One that still has two counts those and names the member left out (`common_cause_partial`). A group is never in both lists. The payload says its availability counts common causes, which the design mix does not.
- **Maintenance** The calendar block is that of the period with the lowest calendar availability. When that is not the worksheet's period, its text names both.
- **Refusals as data** `rbd.NoDiagram` carries a cause and the buses; the route answers 422 `fmeca_period_no_diagram` with `periods`, and the panels word it themselves.

What each `except ValueError` around the diagram does with the new error types (GK A2 condition 3c); each line has a test:

| Reader | Result |
|---|---|
| `mix._availability` | no figure, with the text |
| `bundle_chain._run_ram` | `PeriodDiagramError`: skipped, naming the periods. Others: skipped with `RAM_NO_DIAGRAM` |
| `feedback_template.ram` | skipped, with the text |
| `contingency_dispatch.common_cause_rates` | `ContingencyDispatchError` with the text |
| `mc_loop_runner._diagram_names` | the elements of the periods that have a diagram; none when no period has one |
| `/results/fmeca`, `fmeca.xlsx` | 422 `fmeca_period_no_diagram` with `periods`; plain text on a flat project |
| common-cause and maintenance editors | 422 `cc_no_diagram` / `mw_no_diagram` with `periods`, only when no period has a diagram |

UX (62)'s seven conditions:

| | Condition | Where |
|---|---|---|
| 1 | First line, and when it names the groups | `periodWords` in `FmecaPeriods.tsx`, a tie included |
| 2 | "All investment periods" table with "Downtime (h per year)" | `PeriodTable` |
| 3 | The count line names the period | `RamSummary.tsx` |
| 4 | The diagram table and the download name the period | `RbdSection.tsx`, `FmecaDownload.tsx`, `fmeca-<period>.xlsx` |
| 5 | One sentence per refused period, from data | `refusedSentence`, from the 422's `periods`. A missing feeder reads "no connection with a rating feeds the critical bus" in the panel and "no rated branch feeds the critical bus" from the engine, whose text stays as on master |
| 6 | Groups left out read "not counted" | `groupLines` |
| 7 | Nothing said twice with #3085 | @@3085@@ |

The rows' "Lowest cut-set order: Not established" stays, because that figure is not known. **Known fault, already on master and carried by the new rows per period:** in a capped search, an element beside the capped block can claim too high an order. With `Parallel(x, 299-of-300)`, `x` is in a cut set of order 3 and reads ">3". Single points of failure are not affected. Issue 28 fixes it in a separate PR directly after this one (GK A2 (6)). Also filed, not fixed here: without periods, Guided does not say that a search was cut short (issue 27).

## Screenshots

In `.scratch/gridspine-coherence-2026-12-22/shots/staged-fmeca/`, taken with `scripts/staged-fmeca-shots.mjs` on the real API and `eh_datacenter_staged`. **Only `periods` is the unchanged answer of the API.** For `no-load-capped`, `groups` and `refused` the script alters the route's answer in the browser, so they show how the panels read those states, not that this project reaches them. In `no-load-capped` that covers 2027 (no critical load) and 2030 (search cut short, "None"): **"None" for 2030 is not a real result.**

The script prints refused reads (409): `study-chain/assumptions` in Expert, and once `results/displayed/fmea`. The first gives up when another read holds the network's lock; filed as issue 26. No picture shows it.

## Tests

- `prepush.sh`: @@PREPUSH@@
- Affected backend tests on the head: 56 files, 2,893 passed, 0 failed, on `a7d7dabd` (before the master merge). These are the files that name the changed functions and fields (FMECA, reliability diagram, common-cause groups, maintenance windows, RAM chapters, chat reads), the tool and route contracts, and the Monte Carlo readers. The batch runs the full suite.
- A two-axis code review ran twice, the second time on the capped search and the wording. A separate check of 5,500 random diagrams (2,161 of them capped) against a brute force found no wrong list of single points of failure. Its findings are fixed here or named above.
- `mutants.py` ran on every changed backend module. No mutant is left without a test that fails on it or a reason:

| Module | Mutants | Result |
|---|---|---|
| `rbd` | 18 | 15 killed; a test added since covers the other 3 |
| `common_cause` | 10 | killed |
| `fmea_sweep_runner` | 55 | 54 killed; the last (`periods` missing) has a test added since |
| `fmeca` | 16 | 12 killed; a test added since fails on the 2 at exactly the cap; 2 remove the search limit and never finish |
| `ram_inputs` | 1 | killed |
| `chapters` | 18 | killed, by `test_report_ram.py` and `test_adequacy_fmeca_periods.py` together |
| `chat_dispatchers/study_chain_reads` | 10 | killed, by `test_adequacy_fmeca_periods.py` and `test_dc_study_chain_read_tools.py` together |
| `routers/results`, `routers/reports` | 8, 13 | killed |
| `mc_loop_runner`, `views_adequacy` | 0 | no line the tool can mutate |

## Merge danger

Two-way door: no stored data is rewritten. A staged project's FMECA shows new figures. Saved groups and windows stay as they are.

## Checklist

**Required:**
- [x] Changes are tested locally and behave as expected.
- [x] Code and workflow changes are documented.
- [x] A release note is added as a new file under `doc/release-notes.d/` (see its `README.md`); `doc/release_notes.md` is not edited directly.
- [ ] The description is human-written and any AI-generated content is marked. (Not human-written: this description is AI-generated.)

Session: session_01G7qCunLGsge9Q9rwqNKANJ

🤖 Generated with [Claude Code](https://claude.com/claude-code)

https://claude.ai/code/session_01G7qCunLGsge9Q9rwqNKANJ
