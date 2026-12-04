"""The finance engine's figures are the same bits on every CPU (.scratch/finance-engine/03).

numpy routes float64 `**` on an array through a SIMD routine on AVX-512 hosts and
through libm elsewhere; the two differ in the last bits, so a re-run on another
host moved a stored IRR and a checked answer pinned to it was refused on replay.
Each run below is a fresh interpreter; the second has numpy's AVX-512 targets
turned off. On a host without AVX-512 the two runs are the same build path, so
this goes red only on an AVX-512 host (this repo's CI runners are mixed).
"""

from __future__ import annotations

import json
import os
import pathlib
import subprocess
import sys

import numpy as np
import pytest

from services.finance.metrics import powers

BACKEND = pathlib.Path(__file__).resolve().parents[1]
NO_AVX512 = (
    "X86_V4 AVX512_ICL AVX512_SPR AVX512F AVX512CD AVX512_SKX AVX512_CLX AVX512_CNL"
)

PROBE = r"""
import json, logging, warnings
warnings.filterwarnings("ignore"); logging.disable(logging.CRITICAL)
import numpy as np
from services.finance import cashflow, engine, lcos, metrics
from tests.fixtures.investment_case.sam import sam_case as S

def bits(x):
    if isinstance(x, dict):
        return {str(k): bits(v) for k, v in x.items()}
    if isinstance(x, (list, tuple, np.ndarray)):
        return [bits(v) for v in (x.tolist() if isinstance(x, np.ndarray) else x)]
    if isinstance(x, (float, np.floating)):
        return float(x).hex()
    return x if isinstance(x, (int, str, bool, type(None))) else repr(x)

rates = np.linspace(0.01, 0.2, 191)
cash = [-200.0, 50.0, 120.0, 80.0]
series = [-1000.0] + [95.0 + 3.0 * i for i in range(29)]
k = np.array([0, 0, 1, 2, 3, 4, 5, 7, 9, 12, 20, 30])
out = {
    "npv": [metrics.npv(r, series) for r in rates],
    "irr": [metrics.irr(cash)[0], metrics.irr(series)[0], metrics.irr([-100.0, 60.0, 60.0])[0]],
    "lcos_pv": [lcos._pv(np.array(series), r) for r in rates],
    "degradation": [cashflow.degradation_factor(d, k) for d in (0.005, 0.0071, 0.013, 0.025)],
}
for name in ("s1", "s2", "s3"):
    r = engine.run_case(S.to_finance_case(name), layers=S.sam_tax_layers(name))
    out["engine_" + name] = {"metrics": r.metrics, "cash": r.cash}
print(json.dumps(bits(out), sort_keys=True))
"""


def _run(disabled):
    env = dict(os.environ, PYTHONHASHSEED="0")
    env.pop("NPY_DISABLE_CPU_FEATURES", None)
    if disabled:
        env["NPY_DISABLE_CPU_FEATURES"] = disabled
    done = subprocess.run(
        [sys.executable, "-c", PROBE],
        cwd=BACKEND,
        env=env,
        capture_output=True,
        text=True,
        timeout=300,
    )
    assert done.returncode == 0, done.stderr[-2000:]
    return json.loads(done.stdout.strip().splitlines()[-1])


def test_the_finance_figures_do_not_depend_on_the_cpus_simd_features(record_property):
    from numpy._core._multiarray_umath import __cpu_features__

    # On a host without AVX-512 both runs take the same path and this cannot go red: record which it was.
    record_property("numpy_x86_v4", bool(__cpu_features__.get("X86_V4")))
    native, plain = _run(None), _run(NO_AVX512)
    moved = sorted(key for key in native if native[key] != plain[key])
    assert not moved, f"figures moved with numpy's AVX-512 paths off: {moved}"


def test_powers_is_whole_exponent_power_in_any_order_and_refuses_the_rest():
    e = np.array([3, 0, 0, 1, 7, 2])
    assert powers(1.07, e).tolist() == pytest.approx(
        [1.07 ** int(x) for x in e], rel=1e-15
    )
    grid = powers(np.array([0.5, 2.0]), np.arange(4))
    assert grid.shape == (2, 4) and grid.tolist() == [
        [1.0, 0.5, 0.25, 0.125],
        [1.0, 2.0, 4.0, 8.0],
    ]
    assert powers(0.0, np.array([0, 1])).tolist() == [1.0, 0.0]
    assert powers(1.1, np.array([], dtype=int)).shape == (0,)
    from services.finance import metrics

    assert (
        metrics.npv(0.05, []) == 0.0 and metrics.irr([])[0] is None
    )  # master's answers
    with pytest.raises(TypeError):
        powers(1.07, np.array([0.5, 1.0]))  # mid-year discounting is not whole years
    with pytest.raises(ValueError):
        powers(1.07, np.array([1, -1]))
    with pytest.raises(ValueError):
        powers(1.07, np.arange(4).reshape(2, 2))
    with pytest.raises(ValueError):
        powers(np.ones((2, 2)), np.arange(3))


def test_the_irr_scan_at_each_grid_rate_is_npv_there_to_the_bit():
    """The IRR solver (brentq) re-evaluates a bracket's ends with `npv`; a scan that summed in another order
    put a grid-point root (NPV ±3e-11) on the wrong side and the IRR raised (two-leg PPA)."""
    from services.finance import metrics

    rng = np.random.default_rng(7)
    for n in (2, 4, 9, 26, 61):
        c = np.concatenate([[-1000.0], rng.uniform(-50.0, 200.0, n - 1)])
        scan = metrics._discounted_sum(c, 1.0 + metrics._GRID)
        assert [float(v) for v in scan] == [metrics.npv(r, c) for r in metrics._GRID]
