# Performance review, 22 December 2026

Status: measured on master `f11b1555`. Proposals are in `issues/`: 01 and 07 are `ready-for-agent`, the rest `needs-triage`.

## Summary for the owner

**The solver is not what people wait for.** On the three staged templates HiGHS takes about 10% or less of a solve or a study. The rest is mostly our own code repeating work it has already done.

- **App.** On the staged microgrid, a solve, study, grid run, one pass of result reads, report and workbook take about 185 s. Four changes brought that to 133-144 s in a trial, with identical results (issues 03-06). On the staged data centre the saving is smaller, 142-149 s to 116-123 s.
- **CI.** The slowest backend shard has a median of 78 min, while the average shard takes 50. One cause is already fixed (#3051): a 1 MB test name made the shard that ran it wait a median of 816 s after its tests had finished. The other cause is uneven shards. Packing them by measured time would cut the slowest from about 74 to 51 min in simulation (issue 01).
- **More than one API process gives wrong data.** Edits went missing, a job was queued twice, and starting a second process corrupted the first one's queue. Nothing refuses such a start. The start commands I found in the repo use one process (issue 02).
- **The macOS app build probably cannot finish any more.** It runs the whole test suite one test at a time with a 4-hour limit. The suite now holds about 12.4 hours of test time on CI's Linux runners. The build last ran on 13 October (issue 07).
- **Many users.** Results pages top out at about 14 requests a second. While another project solves, light requests fall from about 110-140 to about 20 a second, because the solve shares the API's process (issue 09).

**Suggested order:** 01, 02 and 07 first: small, and no effect on results. Then 03-06 for the app, then 08 for remote users. 09 is the large one, and is only worth it if several people will share a server.

**Decided by the owner on 22 December:**

- ONE-PROCESS-1 (02): a second API process on the same store refuses to start. A design for several processes sharing projects follows, and goes to the owner before any building.
- FINGERPRINT-1 (03): the hash is reused only within one request or one evidence capture.
- POLL-1 (11): one "what changed" request every 3 s replaces the separate polls.

## Proposals, ranked

Size: S is up to a day, M a few days, L more. "Trial" means measured with a throwaway patch, "simulated" means computed from recorded times.

| # | Proposal | Gain | Evidence | Size | Risk |
| --- | --- | --- | --- | --- | --- |
| [01](issues/01-pack-shards-by-duration.md) | Pack CI shards by measured time | slowest shard 74 → 51 min | simulated, 8 runs | S | low; same tests run |
| [02](issues/02-refuse-a-second-api-process.md) | Refuse a second API process on one store | prevents wrong data | faults reproduced | S | restarts need a handover |
| [03](issues/03-reuse-the-input-fingerprint.md) | Reuse the network hash within a request or capture | 600-component job 40-42 → 15 s; workbook options 3.8 → 1.0 s | trial | M | stale results shown as current if done carelessly |
| [04](issues/04-build-island-rows-once.md) | Build the island LP rows without repeated merges | staged microgrid solve 19.0 → 13.5 s | trial, same LP matrix | M | low |
| [05](issues/05-cache-short-circuit-checks.md) | Compute short-circuit tables once per set of online units | staged microgrid grid run 67 → 58 s | trial, same CSV files | S | cache must end with the run |
| [06](issues/06-parse-shipped-yaml-once.md) | Parse shipped YAML files once | result reads 8.0 → 5.7 s | trial, same results | S | low |
| [07](issues/07-macos-build-test-gate.md) | Make the macOS build's test gate fit its limit | the build can finish | recorded times; not run | S | tests that fail only in parallel |
| [08](issues/08-compress-and-cache-the-frontend.md) | Compress and cache the frontend files | first load 2.9 → 1.1 s at 20 Mbit/s | trial | S | leave API responses and event streams alone |
| [09](issues/09-solve-in-a-separate-process.md) | Run solves outside the API process | up to ~22 → ~139 requests/s during a solve | upper bound, not tried | L | cancel, logs and results hand-back |
| [10](issues/10-idle-chart-re-renders.md) | Stop charts re-rendering while idle | up to 29,000 renders a minute | measured; cause open | M | low |
| [11](issues/11-merge-the-polls.md) | Merge the polls of an open project | about 47 of 54 idle requests a minute are involved | measured; gain not tried | M | indicators may lag |
| [12](issues/12-load-projects-off-the-event-loop.md) | Load projects off the event loop | removes a 1.1 s stall for everyone | measured; fix not tried | M | context binding is async on purpose |
| [13](issues/13-four-test-workers-per-shard.md) | Try 4 test workers per shard | unknown | shards start 2 workers | S | memory, timing-sensitive tests |
| [14](issues/14-hash-the-remaining-static-files.md) | Content-based names for the 3D models, fonts and sign-in picture | an open window never gets a newer 3D model | found in review of 08 | S | moves files the 3D view loads; needs UX |

## Baseline

### App run time

Seconds of wall time. Single-year templates have 168 snapshots, staged ones 504. One run each. Repeats on the staged templates were mostly within 10%, except report build and docx (up to 29%).

| Stage | Data centre | staged | Hydrogen | staged | Microgrid | staged |
| --- | --- | --- | --- | --- | --- | --- |
| Create | 1.7 | 1.7 | 1.8 | 1.7 | 1.7 | 1.5 |
| Open, cold | 0.16 | 0.21 | 0.16 | 0.19 | 0.17 | 0.16 |
| Solve job | 3.5 | 8.1 | 4.1 | 7.8 | 3.6 | 18.9 |
| – HiGHS | 0.03 | 0.37 | 0.05 | 0.76 | 0.02 | 0.79 |
| – linopy, without HiGHS | 0.37 | 0.91 | 0.40 | 0.62 | 0.31 | 2.8 |
| – PyPSA model build | 0.65 | 1.7 | 0.88 | 1.8 | 0.59 | 1.4 |
| – netCDF writes | 0.43 | 0.56 | 0.56 | 0.65 | 0.50 | 0.54 |
| – remainder, mostly app code | 2.0 | 4.6 | 2.2 | 3.9 | 2.2 | 13.4 |
| Adequacy sampling | 0.24 | 0.50 | 0.23 | 0.37 | 0.22 | 0.44 |
| Guided study | 23.1 | 56.3 | 22.0 | 43.3 | 10.7 | 78.0 |
| – HiGHS (number of solves) | 0.34 (11) | 2.0 (11) | 0.42 (10) | 4.5 (10) | 0.12 (6) | 2.4 (6) |
| Grid run | 26.9 | 61.9 | 40.2 | 72.9 | 25.7 | 66.4 |
| All result reads | 5.0 | 7.3 | 5.7 | 7.6 | 4.9 | 8.1 |
| Report build | 3.0 | 4.7 | 3.1 | 4.4 | 3.0 | 4.1 |
| Report as Word file | 3.8 | 5.6 | 3.2 | 4.4 | 3.5 | 5.8 |
| Results workbook | 2.1 | 4.6 | 2.3 | 4.1 | 2.1 | 4.0 |
| Network workbook | 3.8 | 5.5 | 4.6 | 5.5 | 4.3 | 5.4 |

Trial of issues 03-06 together, staged templates. "Before" is the original and the repeat run, "after" the patched runs. The solved network, the study report and all grid-run CSV files hashed the same before and after.

| Stage | Microgrid before | after | Data centre before | after | Hydrogen before | after |
| --- | --- | --- | --- | --- | --- | --- |
| Solve job | 18.9, 19.0 | 12.7, 13.3 | 8.1, 8.6 | 6.9, 6.9 | 7.8, 7.9 | 6.0 |
| Guided study | 78.0, 77.0 | 53.3, 59.8 | 56.3, 51.7 | 51.4, 52.5 | 43.3, 43.7 | 42.0 |
| Grid run | 66.4, 67.4 | 56.0, 58.3 | 61.9, 59.6 | 45.6, 50.9 | 72.9, 80.0 | 60.4 |
| All result reads | 8.1, 8.0 | 3.6, 4.0 | 7.3, 7.1 | 4.1, 4.3 | 7.6, 7.6 | 3.5 |
| Report build | 4.1, 5.0 | 1.6, 2.1 | 4.7, 4.9 | 1.7, 2.0 | 4.4, 4.7 | 2.5 |
| Report as Word file | 5.8, 5.4 | 3.1, 2.9 | 5.6, 6.3 | 3.6, 3.7 | 4.4, 5.7 | 2.2 |

The slowest five, sampled on the staged microgrid (seconds include called functions):

| Stage | Where the time goes | s |
| --- | --- | --- |
| Study, 91 s sampled | `services/solver/island.py:686 add_island_rows` | 52.5 |
| Grid run, 69 s | frequency simulation (its options were declined in `campus-run-time`) | 29.7 |
| | static island checks, `gridspine/static/island_hours.py:234` | 12.0 |
| Solve, 20.6 s | `add_island_rows` | 11.3 |
| | `services/run_evidence.py:996 _capture_retained` | 2.4 |
| Result reads, 8.4 s | `/reports/evidence_hash` | 4.7 |
| Report as Word file, 5.9 s | `routers/reports.py:835 _refuse_stale` | 4.7 |

### API

Median of 5 calls on the slowest of 4 solved projects. "Walk" is one full copy and hash of the network. Counts were traced on the staged hydrogen template. No response is compressed.

| Route | ms | Bytes | gzip | In one request |
| --- | --- | --- | --- | --- |
| results/workbook/views | 5977 | 4,236 | 717 | 43 walks, 77 file opens |
| reports/evidence_hash | 3820 | 121 | 118 | 28 walks, 130 file opens |
| displayed/dispatch | 1404 | 1,922,746 | 414,056 | 1 walk |
| displayed/summary | 1157 | 44,747 | 5,235 | 3 walks |
| displayed/overview | 1079 | 1,202,368 | 274,394 | 1 walk |
| grid-compliance | 884 | 16,393 | 1,853 | parses YAML |
| displayed/prices | 873 | 438,337 | 76,594 | not traced |
| displayed/flows | 831 | 50,080 | 21,388 | not traced |
| results/energy_flows | 776 | 49,702 | 21,125 | not traced |
| results/value_flows | 751 | 13,432 | 1,801 | 20 hashes |

### Frontend

| Measure | Value |
| --- | --- |
| Main script | 5.88 MB, 1.69 MB gzipped, all loaded at start |
| First load of the app, 20 Mbit/s and 40 ms | 2.9 s; 1.1 s compressed |
| Warm load, same link | 0.42 s; 0.46 s compressed |
| Requests a minute, open project left idle | 54 |
| Requests a minute, project in a hidden tab | 2 |
| Component renders a minute, idle on Summary | 1,877 |
| Component renders a minute, idle on Capacity expansion › Operation | 29,023 |
| Production build | 54 s, of which about 50 s is the type check |

### Scalability

| Dimension | What gives first | Status |
| --- | --- | --- |
| Snapshots, 24 to 8,760 | payload and memory: job 3.5 → 12.6 s, peak memory 656 → 1,647 MB, dispatch response 15 KB → 3.1 MB | measured |
| Assets, 15 to 600 components | evidence capture after the solve: job 3.8 → 37.9 s, of which the solve is 10.4 s | measured |
| Users, idle server | about 110-140 light requests/s, or about 14/s mixed with results; at 50 clients the mix has a p95 of 6.2 s | measured |
| Users while another project solves | about 18-23 light requests/s; at 50 clients p95 13.2 s | measured |
| Users reading the project being solved | the solve itself slows from about 21 to 83 s with 50 clients | measured |
| First request after a restart, 8,760 h | blocks every user for 1.1 s | measured |
| Two API processes | wrong data and duplicate jobs | measured |
| Solve queue | one solve at a time by default for all organisations (`services/solve_queue.py:76`) | read in code |
| Projects in memory | the limit of 5 is soft: every live session's project stays (`services/pypsa_service.py:1145`) | read in code |
| netCDF files | one lock for the whole process | read in code |
| SQLite | no lock errors in the logs checked; writes under load were not tested | measured, reads only |
| Postgres | would not make two processes safe: networks, results and the queue live in process memory | read in code |

### CI and deployment

141 completed "Test" runs, 19-22 December. 62 of them ran the backend suite.

| Job | Median min | Max min |
| --- | --- | --- |
| Slowest backend shard of a run | 78-79 | 103 |
| Average backend shard of a run | 50 | |
| Gridspine | 36 | 50 |
| GUI template journeys, pull request | 30 | 37 |
| Pilot gate and QA drivers | 16 | 20 |
| GUI frontend | 15 | 20 |
| GUI owner journeys | 9 | 10 |
| Unit | 2.5 | 3.2 |

- **Queueing:** jobs on pull requests waited a median of 0.1 min, 90% of them under 6.3 min.
- **Setup:** only about 1-1.5 min of a shard is outside the tests, so caching has little left to give there.
- **Test time:** 59,634 tests take about 44,700 s. The 1,350 tests of 5 s or more take 46% of the time (one run).
- **Longest file:** `test_energy_hub_templates_e2e.py`, 1,181 s.
- **Container images:** 1.5-2.5 min on master, 3-3.5 min on a pull request.
- **Backend cold start:** 5.0-5.6 s, of which 4.6 s is imports.
- **Gridspine sharding** is already filed as `.scratch/ci-gridspine-runtime/issues/01`; I added these times there.

#3051, before and after: the shard with the 1 MB test name closed 39 s after its tests finished, against a baseline median of 816 s. That is one run, and 5 of the 62 baseline runs were also under 65 s, so later runs need to confirm it.

## Tried, not worth doing

- Handing the solver its problem in memory saves 0.5-0.8 s in the linopy step but changes the last digits of results.
- A faster index comparison, and handing grid workers their data by file, made no measurable difference.

## Limits

- One 4-CPU cloud container shared with other measurements. Treat differences under 10% as noise.
- Concurrency clients shared one user session and ran on the same machine as the server.
- Larger models were copies of one hub, not a real large network.
- The trial patches are experiments. No repo tests were run against them.
- Not measured: Postgres, concurrent writes, more than one solve at a time, memory with many open projects, pages that need a study id, and the four app changes on single-year templates.
- The proxy blocks the Actions cache API, so I could not read cache hit rates.

## Reproduce

The scripts are measurement throwaways with fixed paths: the repo at `/home/user/pypsa-eur` with its pixi `test` environment, and the scripts at `/tmp/perf`. They write only under `/tmp/perf`.

```bash
cp -r .scratch/performance-2026-12-22/scripts /tmp/perf && mkdir -p /tmp/perf/{out,api/out,apprun/out}
PY=/home/user/pypsa-eur/.pixi/envs/test/bin/python

# App run time: build the templates, baseline, then the patched run
cd /tmp/perf/apprun && $PY build_templates.py && ./all.sh --tag base
$PY -B bench.py eh_microgrid_staged --tag all --patch rows,digest,yaml,island && python3 cmp.py

# API: routes, then concurrency (idle, solve, multi, cold) and larger models
cd /tmp/perf/api && ./serve.sh 8765 data 1
$PY setup.py 8765 data eh_datacenter eh_h2_hub_staged eh_microgrid_staged eh_ipp_hybrid
$PY routes.py 8765 data 5 out/r.json eh_h2_hub_staged
./serve.sh 8766 data2 1 && $PY mkprojects.py 8766 data2 && kill $(cat data2/pid)
$PY mkscale.py data2 && ./scale.sh x_snap_8760 x_ast_40
bash concrun.sh multi   # needs data5: a copy of `data`, solved with setup.py

# Frontend: in a copy of pypsa-gui/frontend, run build.sh, then
cd /tmp/perf/run && node load.js 8913 <copy>/dist gz

# CI: three pages of runs, their jobs and logs, then the shard analysis
cd /tmp/perf/ci && for p in 1 2 3; do gh api "repos/MLHaoChang/pypsa-eur/actions/workflows/test.yaml/runs?per_page=100&page=$p" > runs$p.json; done
python3 jobs.py . && python3 sum.py . && python3 gapall.py && python3 cause.py && python3 get.py && python3 sim.py
```
