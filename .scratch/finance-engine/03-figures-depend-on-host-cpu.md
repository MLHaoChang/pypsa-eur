<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 03 — Finance figures depend on the host CPU (numpy's AVX-512 `**`)

Status: done (#2376); merged 2026-12-04, checked against master 2026-12-30
Found by: the AA36 flake (`test_a_record_stored_by_masters_code_replays_with_its_own_text`, red in CI on #2341 shard 2, #2363 shard 4 and #2368 shard 8, green locally and on rerun). Diagnosis accepted by GK B (83), plan A.

## Symptom

A checked answer's evidence pins a digest of the stored investment-case report. On #2341 the replay was refused because `headlines.project_post_tax_irr` was `0.11250840301929513` when stored and `0.11250840301929535` when recomputed. In production the same thing happens when one case is re-run with the same assumptions on a host with a different CPU: the IRR, NPV, LCOE, LCOS or a degraded cash row moves in the last bits, and every answer pinned to the earlier report is refused.

## Cause

numpy computes float64 `**` on an array with a SIMD routine on hosts that have AVX-512 (numpy CPU feature `X86_V4`) and with libm elsewhere. The two disagree in the last bits for about 10% of inputs. `brentq`, with its 1e-14 tolerance, carries the difference into the IRR's last bits. GitHub's runners have mixed CPUs, and master's AA36 fixture was captured on an AVX-512 host.

Summation order, thread count and dict/set order were ruled out: `np.sum` gives the same bits with AVX-512 on and off.

## Evidence

```
python -c 'from services.finance import metrics; print(repr(metrics.irr([-200.0, 50.0, 120.0, 80.0])[0]))'
# 0.11250840301929513   (AVX-512 host: the fixture's bits)
NPY_DISABLE_CPU_FEATURES="X86_V4 AVX512_ICL AVX512_SPR" python -c '...same...'
# 0.11250840301929535   (#2341's "now" bits)
```

Over 20,001 rates in [0.05, 0.2] with t = 0..3, numpy's `(1 + r) ** t` differed from Python's `**` in 2,068 cells with AVX-512 on, and in 0 with it off.

## The array `**` sites (all fixed by `metrics.powers`)

| Site | Base | Exponent |
|---|---|---|
| `metrics.py` npv | scalar `1 + rate` | `arange(n)` |
| `metrics.py` irr scan grid | 1-D `1 + _GRID` (2,090 rates) | `arange(n)` |
| `lcos.py` `_pv` | scalar `1 + rate` | `arange(n)` |
| `cashflow.py` `degradation_factor` (constant rate) | scalar `1 - d` | `max(k - 1, 0)`: whole numbers, with repeats and gaps |
| `engine.py` LCOE nominal | scalar `1 + r` | `arange(n)` |
| `engine.py` LCOE real | scalar `1 + rr` | `arange(n)` |

No site uses a fractional (mid-year) exponent. `powers` raises on a fractional, negative or multi-dimensional exponent; it never rounds one.

Every other `**` in `services/finance/` and `harness/investment_calculations.py` has a Python-float or numpy-scalar base with a scalar exponent, which goes through libm and not the SIMD routine. Those include debt, replacements, escalation, incentives, business_case and degradation's DoD exponent. No site uses `np.exp`, `np.log*`, `np.expm1` or `np.float_power`.

## Fix

`metrics.powers(base, exponents)` builds the powers by repeated IEEE multiplication (`np.multiply.accumulate`), which gives the same bits on every CPU. The error grows by at most about k/2 ulp at exponent k, below 1e-14 relative over a 60-year horizon.

Regression test: `tests/test_finance_cpu_reproducible.py` runs npv, irr, lcos `_pv`, degradation and three SAM engine cases with AVX-512 on and off, and asserts equal bits.

### A second, latent defect the fix exposed

The IRR scan summed its 2-D rows in a different order than `npv`'s 1-D `np.sum`. On master the scan's value at a grid rate already differed from `npv` there in 679 of 6,270 cells (three random series). With the new powers, `test_finance_two_leg`'s solved financial PPA puts the IRR exactly on a grid rate (8 %). The scan read −3.1e-11 there while `npv` read +4.2e-11, so brentq refused the bracket ("f(a) and f(b) must have different signs"). `metrics._discounted_sum` now sums strictly in year order (a cumulative sum) for both. Each scan row is then `npv` to the bit, and `test_the_irr_scan_at_each_grid_rate_is_npv_there_to_the_bit` pins it.

## Out of scope (residual)

A full study run (`test_engine_adapter_case_golden` bundles) also moves the battery `cycle_counts` with AVX-512 off: the solver's state-of-charge series differs in its last bits (HiGHS's P-D objective error 4.2825e-14 vs 4.2905e-14). That is upstream of the finance engine (the PyPSA solve, GK A's area). An answer is pinned to a stored report, not to a re-solve, so this does not move a stored answer's digest unless the study is re-solved.

## Comments
