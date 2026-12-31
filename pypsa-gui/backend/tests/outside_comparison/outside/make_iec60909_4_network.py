# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""Build ``published/iec60909_4_network.json`` from pandapower's own test file.

Run once, not by the tests::

    python -I make_iec60909_4_network.py <pandapower checkout>/pandapower/test/shortcircuit/test_iec60909_4.py \
        ../published/iec60909_4_network.json

The file is from pandapower commit 9860f08; the app pins 3.1.2, which has no
``create_lines(line_params=...)``, so the same lines are made one by one.
"""

import ast
import sys
import numpy as np
import pandapower as pp

src = open(sys.argv[1]).read()
fn = next(
    n
    for n in ast.parse(src).body
    if isinstance(n, ast.FunctionDef) and n.name == "iec_60909_4"
)
calls = {ast.unparse(c.func) for c in ast.walk(fn) if isinstance(c, ast.Call)}
print("calls:", sorted(calls))
assert all(
    c.startswith("create_") or c in ("pandapowerNet", "np.sqrt", "range") for c in calls
), calls
ns = {"np": np, "pandapowerNet": pp.create_empty_network}
ns.update({c: getattr(pp, c) for c in calls if c.startswith("create_")})


def lines(net, from_buses, to_buses, name, length_km, line_params):
    # 3.1.2 has no create_lines(line_params=...): the same lines, one call each way.
    f_, t_ = np.atleast_1d(from_buses), np.atleast_1d(to_buses)
    for f, t, n, km in zip(
        f_, t_, np.broadcast_to(name, len(f_)), np.broadcast_to(length_km, len(f_))
    ):
        pp.create_line_from_parameters(
            net, int(f), int(t), float(km), name=str(n), **line_params
        )


ns["create_lines"] = lines
exec(compile(ast.Module([fn], []), "pp_test_network", "exec"), ns)
pp.to_json(ns["iec_60909_4"](), sys.argv[2])
