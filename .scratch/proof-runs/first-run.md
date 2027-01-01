# First-run evidence

Ran on 1 January 2027 from repository base
`2d2dd9cac88aa1beffb95b0a6ff9c63688037d8f`. The tested CLI and test file match
commit `1ce0730951e4c338a18d757708273efd263fa174` with tree
`3234fdc967ecf2a1117f2d4da65ac04a13e8cea4`. Both series used those same files.

| Tested file | SHA-256 |
| --- | --- |
| `pypsa-gui/backend/smoke/start_to_report.py` | `f432ed0b09450241ddbd6c3f56f1a5b8655661e1db7056a46670adda29f0d460` |
| `pypsa-gui/backend/tests/test_start_to_report.py` | `955767673f004853bec95100fa7164f0c0fa40e8be2b99a4bf9ca7339562aa0e` |

The machine ran x86-64 Linux 6.18.64, with a cgroup CPU quota of four cores
and a 16 GiB memory ceiling. The worker used Python 3.12.14, PyPSA 1.1.2,
Linopy 0.8.0, HiGHS 1.16.1, and python-docx 1.2.0. Each template used its
shipped 168-hour week and ran serially with one solver thread, a 5 GB
address-space limit, and a 20-minute wall deadline.

| Template | Run | Project | Preflight | Solve | Readback | Report | Checks | Wall time |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `eh_datacenter` | Standard | ok 9.971 s | ok 0.144 s | ok 4.742 s | ok 0.693 s | ok 4.935 s | ok 0.027 s | 22.112 s |
| `eh_microgrid` | Standard | ok 8.075 s | ok 0.125 s | ok 6.210 s | ok 0.661 s | ok 4.479 s | ok 0.026 s | 20.914 s |
| `eh_h2_hub` | Standard | ok 7.834 s | ok 0.120 s | ok 3.648 s | ok 0.996 s | ok 4.767 s | ok 0.029 s | 18.637 s |
| `eh_datacenter` | Network blocked | ok 8.175 s | ok 0.149 s | ok 4.726 s | ok 0.728 s | ok 4.831 s | ok 0.026 s | 20.023 s |
| `eh_microgrid` | Network blocked | ok 7.812 s | ok 0.119 s | ok 6.383 s | ok 0.672 s | ok 5.503 s | ok 0.028 s | 21.953 s |
| `eh_h2_hub` | Network blocked | ok 9.065 s | ok 0.129 s | ok 3.665 s | ok 1.058 s | ok 4.941 s | ok 0.026 s | 20.400 s |

Every run exited 0. Each preflight reported one
`profile_and_outage_modelled` warning. All solves were optimal, all six
Word files opened as valid DOCX archives, and both shipped report audits passed.

| Template | Affected assets in preflight warning | Saved total cost at report precision (EUR) | Saved missed load (MWh) | Matching report values |
| --- | --- | ---: | ---: | ---: |
| `eh_datacenter` | `rooftop_pv` | 48,127,671 | 0.000 | 15 |
| `eh_microgrid` | `pv_plant`, `wind_turbines` | 3,642,289 | 0.000 | 14 |
| `eh_h2_hub` | `solar_park`, `wind_farm` | 7,775,921 | 0.000 | 14 |

A direct check of the persisted NetCDF and lost-load sidecars confirmed the
objective plus its constant at report precision and zero lost load in every
snapshot. The matched report values include the per-asset sizes and solve status.

The network-blocked series inherited a Linux seccomp filter across `exec`.
It denies `socket` and `socketpair` for every family except `AF_UNIX`. A child
probe confirmed `EPERM` for both IPv4 and IPv6 and working local IPC. Per
template, every stage verdict and reason, including all printed sizes, matched
the standard run. Each CLI invocation, stage journal, and worker log was
captured separately.

## Regression evidence

The new test file failed collection on the base because the smoke module was
absent. All 19 focused tests passed with the normal backend fixtures without
invoking a solver. The same file ran in 5.714 seconds wall time with the global
backend fixtures omitted and an isolated in-memory database and test secret
supplied. Ruff lint and formatting checks passed.

| Controlled fault | Regression result |
| --- | --- |
| Return success whenever the last stage is ok after an earlier failure | Test failed because the faulty exit code was 0 |
| Compare figures after rounding both to whole numbers | Test failed because it missed 10.12 versus 10.13 in the labelled DOCX cell |
| Pass an API key through to the worker | The real child reported that the synthetic `OPENAI_API_KEY` name was present and the test failed |

The controlled faults ran in temporary test overrides. The implementation
contains none of them, and no product defect needed a strict expected failure.

## Corrected-source repeat

Reran all six cases on 1 January 2027, serially with the same worker limits
and inherited Linux network filter for the second series. Both series
used smoke script SHA-256
`c5d01dcb06508d86938551deacd868bc37a5ae53a8e74b1035f22483a6506c09`
and test file SHA-256
`5f10c5edc5d8ba410ec9717efffbe8ac0d1e754d55b2815838794c7b98cfbfdb`.

| Template | Run | Project | Preflight | Solve | Readback | Report | Checks | Matching report values |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `eh_datacenter` | Standard | 10.163 s | 0.168 s | 6.365 s | 0.908 s | 6.777 s | 0.026 s | 15 |
| `eh_datacenter` | Network blocked | 8.138 s | 0.137 s | 4.764 s | 0.764 s | 4.794 s | 0.029 s | 15 |
| `eh_microgrid` | Standard | 9.654 s | 0.119 s | 6.180 s | 0.987 s | 4.961 s | 0.028 s | 14 |
| `eh_microgrid` | Network blocked | 7.481 s | 0.118 s | 6.099 s | 0.776 s | 4.624 s | 0.026 s | 14 |
| `eh_h2_hub` | Standard | 7.977 s | 0.110 s | 3.535 s | 1.058 s | 4.687 s | 0.027 s | 14 |
| `eh_h2_hub` | Network blocked | 7.536 s | 0.120 s | 3.532 s | 0.998 s | 4.756 s | 0.028 s | 14 |

All six invocations exited 0. Paired stage verdicts and reasons were
identical, including saved missed load of 0.000 MWh. The readback required
a finite persisted capture for each positive value of lost load, and all six
DOCX archives passed integrity checks.

The correction baseline reproduced 11 targeted test failures. The corrected
focused suite passed 32 tests in 4.88 seconds. The three controlled faults
above each failed their targeted test again. Ruff and the repr guard passed.
