# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""The exact input fingerprint of the EH templates must not depend on the CPU's SIMD kernel.

Array ``np.exp``/``np.sin``/``np.cos`` differ in the last bit between CPUs. Replacing them with a
scalar ``math`` loop reproduces that difference on any machine; every profile is rounded right
after the call (``eh_templates._cpu_stable``, #1881), so the exact fingerprint must not move.
"""
import importlib.util
import math
import pathlib
import sys
from contextlib import contextmanager
from types import SimpleNamespace

import numpy as np
import pytest

_DIR = pathlib.Path(__file__).resolve().parents[1] / "project_templates"


def _load(name, filename):
    spec = importlib.util.spec_from_file_location(name, _DIR / filename)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


T = _load("_eh_templates_for_site", "eh_templates.py")
SITE = _load("_eh_site_for_cpu_stable_test", "eh_site.py")


def _scalar(fn):
    def swapped(a):
        arr = np.asarray(a, dtype=float)
        return np.array([fn(v) for v in arr.ravel()]).reshape(arr.shape)
    return swapped


@contextmanager
def _scalar_transcendentals():
    saved = (np.exp, np.sin, np.cos)
    np.exp, np.sin, np.cos = _scalar(math.exp), _scalar(math.sin), _scalar(math.cos)
    try:
        yield
    finally:
        np.exp, np.sin, np.cos = saved


def _exact(n):
    from services.solver_service import SolverConfig
    from services.workflow_tools import _network_input_fingerprint

    ctx = SimpleNamespace(network=n, solver_state={"solver_config": SolverConfig()}, user_ts={},
                          name="t")
    return _network_input_fingerprint(ctx, exact=True)


def _site(profile):
    return lambda: SITE.build_eh_site({"load_profile": profile})


_CASES = {
    "eh_site_hospital": _site("hospital"),
    "eh_site_campus": _site("campus"),
    "eh_site_flat": _site("flat"),
    "eh_ipp_hybrid": lambda: T.BUILDERS["eh_ipp_hybrid"](),
    "eh_concentrator_staged": lambda: T.BUILDERS["eh_concentrator_staged"](),
}


@pytest.mark.parametrize("case", sorted(_CASES))
def test_exact_fingerprint_is_independent_of_the_exp_kernel(case):
    build = _CASES[case]
    # The concentrator's first build in a process differs from every later one (grid_import's
    # efficiency2 is NaN once), a quirk unrelated to the kernel; warm up so both sides are later builds.
    build()
    plain = _exact(build())
    with _scalar_transcendentals():
        swapped = _exact(build())
    assert plain == swapped


def test_build_py_load_shape_is_independent_of_the_exp_kernel():
    plain = _load("_build_plain", "_build.py").LOAD_SHAPE
    with _scalar_transcendentals():
        swapped = _load("_build_swapped", "_build.py").LOAD_SHAPE
    assert [float(v).hex() for v in plain] == [float(v).hex() for v in swapped]
