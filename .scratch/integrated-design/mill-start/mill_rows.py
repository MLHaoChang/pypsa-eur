# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""mill_rows.py <folder of solved .nc>: the motor-start rows, the harmonic row and the concentrator's two gates per template."""

import pathlib
import sys
import tempfile

import pypsa
from services import run_gates_concentrator as RC
from services.adequacy import grid_readiness as gr

prof, err = gr._load_profile("eu_rfg_dcc_ce", ())
for f in sorted(pathlib.Path(sys.argv[1]).glob("eh_*.nc")):
    n = pypsa.Network(str(f))
    inp = gr._Inputs(tempfile.mkdtemp(), n, prof, err, None, None)
    ms = [
        (r["id"], r["verdict"], r["project_value"]) for r in gr._motor_start_rows(inp)
    ]
    h = gr._harmonic_row(inp)["verdict"]

    def g(x):
        return (
            getattr(x, "value", None)
            if hasattr(x, "value")
            else type(x).__name__ + " " + str(getattr(x, "reason", x))[:90]
        )

    print(
        f.stem,
        "| motor",
        ms,
        "| harmonic",
        h,
        "| gate motor:",
        g(RC.motor_start_of(inp)),
        "| gate restart:",
        g(RC.restart_of(inp)),
        flush=True,
    )
