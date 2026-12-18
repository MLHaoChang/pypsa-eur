# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""A template build does not depend on what the process built before (harness issue 226).

PyPSA registers a Link's port 2 process-wide once any network uses one; a Link without `bus2` then read
`efficiency2` as NaN in a fresh process and 1.0 afterwards, so the input fingerprints differed."""

import json
import pathlib
import subprocess
import sys

import pytest

BACKEND = pathlib.Path(__file__).resolve().parents[1]

_SCRIPT = r"""
import sys, types, json
sys.path[:0] = [".", "project_templates"]
import eh_concentrator as C, eh_ammonia as A, eh_templates as T
from services import workflow_tools as W
from services.solver_service import SolverConfig

def fp(n):
    ctx = types.SimpleNamespace(network=n, user_ts={}, solver_state={"solver_config": SolverConfig()})
    return [W._network_input_fingerprint(ctx), W._network_input_fingerprint(ctx, exact=True)]

BUILDS = {"concentrator": lambda: fp(C.build_eh_concentrator_staged(T, years=(2027,))),
          "ammonia": lambda: fp(A.build_eh_ammonia_staged(T))}
target, order = sys.argv[1], sys.argv[2]
if order == "after":  # builds that register port 2 come first
    C.build_eh_concentrator_staged(T)
    A.build_eh_ammonia_staged(T)
out = BUILDS[target]()
print("RESULT" + json.dumps(out))
"""


def _run(target: str, order: str) -> dict:
    done = subprocess.run(
        [sys.executable, "-c", _SCRIPT, target, order],
        cwd=BACKEND,
        capture_output=True,
        text=True,
        timeout=300,
    )
    assert done.returncode == 0, done.stderr[-2000:]
    return json.loads(done.stdout.rsplit("RESULT", 1)[1])


@pytest.mark.parametrize("target", ["concentrator", "ammonia"])
def test_template_input_fingerprints_do_not_depend_on_process_history(target):
    # Each target is built alone in a fresh process, so it cannot borrow port 2 from another build.
    assert _run(target, "fresh") == _run(target, "after")
