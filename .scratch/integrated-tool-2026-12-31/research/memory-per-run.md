# Memory and time per solve

Measurements for scenarios together §2 and the template timing study. Reference tree
`20b89ef806e219aab608e0b5f63d857996340b6e`. Linux x86_64 on AMD EPYC 9V74, 2 CPU
quota, 8 GiB shared cgroup, 2 GiB address-space limit per measurement. Python
3.12.14, PyPSA 1.1.2, linopy 0.8.0, highspy 1.16.1. Other jobs ran on the host.
One observation per reported cell. Timings include scheduling delays and should
not be used to rank templates or predict production throughput.

Each command starts one fresh process. Peak MiB is that process's absolute high
water RSS, including imports and template setup. Build measures the PyPSA
`create_model` calls. Solver measures native HiGHS `run` calls. Both sum over
calls in the main process, including operational checks where applicable. The
script keeps process-UC check windows serial in this process so they are counted.
Total wall time runs from template construction to return of the native simulation
and includes additional constraint assembly, file transfer and postprocessing.
Build plus solver will therefore be smaller than total. No web server, queue I/O
or live projects. Other native thread pools were requested at one thread.

| Template | Stages × hours | HiGHS threads | Peak MiB | Build s | Solver s | Total s |
|---|---|---|---|---|---|---|
| eh_datacenter | 1 × 168 | 1 | 384.6 | 22.502 | 0.115 | 71.731 |
| eh_microgrid | 1 × 168 | 1 | 391.0 | 22.232 | 0.863 | 107.804 |
| eh_h2_hub | 1 × 168 | 1 | 374.4 | 26.062 | 0.399 | 77.477 |

## Reproduction and remaining runs

The staged data center (3 × 168 hours, 1 thread) was **not measured**. It
reached model construction but exceeded the 300 s process budget on this shared
host. This does not establish that the problem is infeasible or too large.

From `pypsa-gui/backend`, put the repository root and backend on PYTHONPATH.
Run each combination sequentially in its own process, e.g. on Linux

```sh
(ulimit -v 2097152 && MALLOC_ARENA_MAX=2 timeout -k 5 300 python -m smoke.memory_per_run eh_datacenter --threads 1)
```

The last line is JSON for an optimal run only. Verify its snapshot count, stage
count and HiGHS threads before merging rows with other measurements. The two
types of time base have different semantics. The week represents weighted
hours. A year must have 8,760 chronological hours per stage. Do not multiply
the week's results by 52 or relabel a week as a year.

- Week builders are `eh_datacenter`, `eh_microgrid`, `eh_h2_hub`, their
  `_staged` variants, `eh_ammonia_staged` and `eh_site` (campus).
  Cells absent from the table are **not measured** within this shared-host
  run budget. These shipped presets have no native full-year switch.
- **Not measured** on this host: `eh_ipp_hybrid` (annual) and
  `eh_concentrator_staged` (1,030 h per stage by default, add
  `--concentrator-year` for 3 × 8,760 h). Repeat on a host provisioned
  for the larger model, with a longer wall limit and an appropriate memory cap.
  A week cuts through the concentrator's 21-day shipment cycle.
- Repeat with `--threads 2` and `--threads 4` on a quiet host with at
  least five available cores. Neither setting was measured here. Four threads
  would exceed the CPU quota even for a single solve.

## Recommendation

Reserve 4 GB for the application and system. Initially budget 1 GB extra per
measured single-stage week and one HiGHS thread per solve, with at least one CPU
left for the app. This is a conservative planning allowance over the observed
isolated peaks, not a measured upper bound. On this machine that CPU rule allows
one production solve. Do not apply the weekly estimate to year-scale or unmeasured
models. Keep those serial and verify free memory before each run until they have their
own measurements. This experiment changes no scheduling defaults.
