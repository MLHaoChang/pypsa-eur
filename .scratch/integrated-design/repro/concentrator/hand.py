# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# ruff: noqa
# fmt: off
"""Hand case for `nearest-store.patch`: mine 100 an hour, ore stock 500, mill 150, shed 2,000, a shipment of 2,000 in the hours 40 to 49.
Both stores are full before the first shipment (hours 0 to 9). The mill fails in hour 12 and stays out until hour 60."""
import numpy as np
from tests.test_product_system import _network
from services.adequacy import product_dispatch as P
from services.adequacy.product_system import read_system


def site():
    n = _network(240)
    n.add("Bus", ["ore", "product"], carrier=["ore", "concentrate"], unit="t")
    n.add("Generator", "mine", bus="ore", p_nom=100.0)
    n.add("Link", "mill", bus0="ore", bus1="product", p_nom=150.0)
    n.add("Store", "stock", bus="ore", e_nom=500.0)
    n.add("Store", "shed", bus="product", e_nom=2000.0)
    load = np.zeros(240)
    load[0:10] = load[40:50] = 200.0
    n.add("Load", "shipment", bus="product", p_set=1.0)
    n.loads_t.p_set["shipment"] = load
    return n


system = read_system(site())
out = np.zeros(240, dtype=bool)
out[12:60] = True
account = P.Dispatch(system).run({"link:mill": out}, system.year[:240])
print("levels", {t: account.levels[t].round(1).tolist() for t in (0, 4, 9, 11, 39, 49)})
print("missed", {b: float(x.sum().round(1)) for b, x in account.short.items()}, "made up", {b: float(x.sum().round(1)) for b, x in account.made_up.items()})
