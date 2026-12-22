# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""E8-25: the reliability check of the chain feedback loop after a full-year pass.

  python e8_chain_ram.py SAVED_MW LIBRARY_MVA     (pypsa-gui/backend and repo root on PYTHONPATH)

The single-year data-centre template with a sized grid link. SAVED_MW is the
size the project's last solve left (0: never solved). One planning run, then
the check as the loop makes it and with the size the plan really holds.
"""
import dataclasses, logging, sys
logging.disable(logging.WARNING)
import tests.test_sizing_loop_commercial as M
from tests.test_chain_feedback_template import FT, _setup
from services.adequacy import ram_exchange as X
from services.adequacy.rbd import template_rbd

saved, library, L, TARGET = float(sys.argv[1]), float(sys.argv[2]), M.LINK, 0.99
original = M._campus


def campus():
    n = original()
    for col, v in (("p_nom_extendable", True), ("p_nom", 0.0), ("capital_cost", 20000.0), ("p_nom_max", 58.0), ("p_nom_opt", saved)):
        n.links.at[L, col] = v
    return n


M._campus = campus
n, t = _setup(target=TARGET)
t.inp = dataclasses.replace(t.inp, reduce=True, transformer_library_mva=(library,))
state = {"round": 1, "cuts": {}, "firm": None, "derates": {}}
plan = t.plan(state)
real = t.inner["final"]["sizes"][L]
seen = t.ram(plan, state)
m = FT.fixed(t.network, t.caps)
m.links.loc[L, ["p_nom", "p_nom_opt"]] = real
m.links.at[L, "p_nom_extendable"] = False
true = X.availability_check(template_rbd(m), TARGET)
plain = X.availability_check(template_rbd(m, balance_of_plant=False), TARGET)
print(f"RESULT plan {plan['status']}, grid link {real:g} MW, in the sizes handed on: {f'links:{L}' in plan['sizes']}")
print(f"RESULT the loop's check: {seen['value']:.6f} ok={seen['ok']}")
print(f"RESULT with {real:g} MW:   {true['availability']:.6f} ok={true['meets_target']} "
      f"(without the balance-of-plant blocks {plain['availability']:.6f})")
