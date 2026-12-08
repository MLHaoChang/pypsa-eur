# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""A template build does not depend on what the process built before (harness issue 226).

PyPSA registers a Link's port 2 process-wide once any network uses one; a Link without `bus2` then read
`efficiency2` as NaN in a fresh process and 1.0 afterwards, so the input fingerprints differed."""

import json
import pathlib
import subprocess
import sys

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

def build():
    return {"concentrator": fp(C.build_eh_concentrator_staged(T, years=(2027,))),
            "ammonia": fp(A.build_eh_ammonia_staged(T))}

if sys.argv[1] == "fresh":
    out = build()
else:  # after builds that register port 2
    C.build_eh_concentrator_staged(T)
    A.build_eh_ammonia_staged(T)
    out = build()
print("RESULT" + json.dumps(out))
"""


def _run(order: str) -> dict:
    done = subprocess.run(
        [sys.executable, "-c", _SCRIPT, order],
        cwd=BACKEND,
        capture_output=True,
        text=True,
        timeout=300,
    )
    assert done.returncode == 0, done.stderr[-2000:]
    return json.loads(done.stdout.rsplit("RESULT", 1)[1])


def test_template_input_fingerprints_do_not_depend_on_process_history():
    assert _run("fresh") == _run("after")
