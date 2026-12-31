# Memory per solve

Task 104 remains open for the full chronological concentrator year and the
remaining two- and four-thread runs. Timings from this shared machine varied
with other workloads and are omitted. The script retains timings for controlled
runs on a quiet host.

## Single-process observations

One run per row on Linux x86_64, AMD EPYC 9V74, two CPU quota, 8 GiB shared
memory, 2 GiB address-space limit per process. Python 3.12.14, PyPSA 1.1.2,
linopy 0.8.0 and highspy 1.16.1. The underlying templates and solver come
from 20b89ef806e219aab608e0b5f63d857996340b6e. The first three observations
precede the IPP setup and worker instrumentation changes. Each measurement
uses a fresh process and includes imports, setup, the solver and any checks
run serially in that process. The peak is its high-water resident memory.

| Template | Stages × snapshots | HiGHS threads | Solves | Peak MiB |
|---|---:|---:|---:|---:|
| eh_datacenter | 1 × 168 | 1 | 1 | 384.6 |
| eh_microgrid | 1 × 168 | 1 | 1 | 391.0 |
| eh_h2_hub | 1 × 168 | 1 | 1 | 374.4 |
| eh_datacenter | 1 × 168 | 4 | 1 | 388.9 |
| eh_datacenter_staged | 3 × 168 | 1 | 1 | 419.3 |
| eh_microgrid_staged | 3 × 168 | 1 | 1 | 455.3 |
| eh_h2_hub_staged | 3 × 168 | 1 | 1 | 414.8 |
| eh_site (campus) | 3 × 168 | 1 | 1 | 421.8 |
| eh_ammonia_staged | 3 × 168 | 1 | 7 | 550.1 |
| eh_concentrator_staged | 3 × 1,030 | 1 | 13 | 690.6 |
| eh_ipp_hybrid | 1 × 8,760 | 1 | 1 | 618.0 |

The weeks represent weighted hours. The concentrator uses its shipped window.
Only the IPP row covers 8,760 chronological snapshots. Its commercial prices
and contract references must be bound to the network. Writing the files alone
left the export price missing in every hour. Four threads oversubscribe this
machine and provide a memory observation only.

## Capacity planning

Reserve 4 GB for the application and system and leave one CPU free. For the
measured templates with one solver thread and serial checks, 1 GB per solve
is a starting allowance above the observed peaks. Measure again with local
data before relying on it. Keep unmeasured cases serial.

**Budget check workers separately.** The application can use up to the
smaller of the check-window count and the CPU count minus one in additional
processes. On a separate ammonia run the parent peaked at 460.6 MiB and one
spawned worker peaked at 465.0 MiB across three windows and six solves. The
sum of those peaks is 925.6 MiB. The peaks can occur at different times.
Additional workers can exceed the single-process allowance. Do not divide
free memory by the serial table value for parallel checks. No scheduling
defaults change here.

## Repeat the measurements

From pypsa-gui/backend, put the checkout root and backend on PYTHONPATH.
Run one process at a time. Use the final JSON only for successful runs and
check the actual stage count, snapshot count and thread setting.

```sh
(ulimit -v 2097152 && MALLOC_ARENA_MAX=2 timeout -k 10 900 python -m smoke.memory_per_run eh_datacenter_staged --threads 1)
(ulimit -v 2097152 && MALLOC_ARENA_MAX=2 timeout -k 10 900 python -m smoke.memory_per_run eh_ammonia_staged --threads 1 --check-worker)
(ulimit -v 2097152 && MALLOC_ARENA_MAX=2 timeout -k 10 1800 python -m smoke.memory_per_run eh_ipp_hybrid --threads 1)
```

Use the other template names and thread counts in the table for the other
rows. Add `--concentrator-year` for 3 × 8,760 hours on a suitably provisioned
machine. Do not extrapolate a week or break the 21-day shipment cycle. Every
combination missing from the table is unmeasured here.
