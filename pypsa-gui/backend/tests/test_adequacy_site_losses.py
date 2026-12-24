"""The losses inside a site from the network to the hours (E4-41)."""

import numpy as np
import pandas as pd
import pypsa
import pytest

from services.adequacy.link_supply import sampled_fleet
from services.adequacy.mc import _simulate_blocks

HOURS = 24


def _site(eff=0.95, *, own=0.0, wind=0.0, hub=10.6, battery=None, **feeder):
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=HOURS, freq="h"))
    n.add("Bus", ["mv", "it"], carrier="AC", v_nom=10.0)
    outage = {
        "outage_rate_value": 0.0,
        "outage_rate_basis": "FOR",
        "mttr_hours": 24.0,
        "start_failure_rate": 0.0,
    }
    for col in ("outage_rate_value", "mttr_hours", "start_failure_rate"):
        n.generators[col] = pd.Series(dtype=float)
    n.generators["outage_rate_basis"] = pd.Series(dtype=object)
    n.add("Generator", "hub", bus="mv", p_nom=hub, carrier="diesel", **outage)
    if own:
        n.add("Generator", "own", bus="it", p_nom=own, carrier="diesel", **outage)
    if wind:
        n.add("Generator", "wind", bus="it", p_nom=wind)
    if battery:
        n.add("StorageUnit", "b", bus="it", p_nom=battery, max_hours=4, carrier="battery")  # fmt: skip
    n.add("Load", "it", bus="it", p_set=10.0)
    n.add("Link", "feeder", bus0="mv", bus1="it", p_nom=30.0, efficiency=eff, **feeder)
    return n


def _short(n):
    x = sampled_fleet(n)
    [(lole, _eue)] = _simulate_blocks(x, draws=2, seed=0).values()
    return x, lole[0]


@pytest.mark.parametrize("hub, short", [(10.52, HOURS), (10.53, 0)])
def test_the_feeders_loss_is_the_hubs_to_give(hub, short):
    x, hours = _short(_site(hub=hub))
    assert hours == short and [p.name for p in x.parts] == ["it"]


def test_a_feeder_without_loss_leaves_the_study_bit_for_bit():
    x, _ = _short(_site(1.0))
    assert x.parts == ()


def test_own_supply_is_netted_before_the_feeder():
    assert _short(_site(own=6.0, hub=4.22))[1] == 0
    assert _short(_site(own=6.0, hub=4.20))[1] == HOURS
    # Wind that never fails is in the residual, not in the fleet.
    x, hours = _short(_site(wind=6.0, hub=4.22))
    # The wind's side holds the most supply here: the hub is the part then, and gives 95 % of what it sends.
    assert hours == 0 and x.parts[0].buses == {"mv"}
    assert _short(_site(wind=6.0, hub=4.20))[1] == HOURS


def test_a_grid_that_never_fails_reaches_the_reference():
    n = _site(hub=0.5)
    n.add("Bus", "grid", carrier="AC")
    n.add("Generator", "grid", bus="grid", p_nom=100.0, carrier="grid")
    n.add("Link", "poc", bus0="grid", bus1="mv", p_nom=10.03)
    n.links["eh_role"] = ["", "grid_import"]
    assert _short(n)[1] == 0
    n.links.loc["poc", "p_nom"] = 10.01
    x, hours = _short(n)
    assert hours == HOURS and x.parts[0].buses == {"it"}


def test_elcc_puts_wind_back_where_it_stood():
    from services.adequacy.elcc import _resolve

    x = sampled_fleet(_site(wind=6.0), vre_assets=("wind",))
    without = _resolve(x, "vre", "wind")[0]
    assert np.all(x.parts[0].load == 4.0) and np.all(without.parts[0].load == 10.0)


def test_a_battery_that_reaches_one_load_may_give_that_loads_loss_too():
    n = _site(hub=0.0, battery=None)
    n.add("Bus", "other", carrier="AC")
    n.add("Load", "other", bus="other", p_set=5.0)
    n.add("Generator", "there", bus="other", p_nom=1.0)
    n.add("Link", "in", bus0="other", bus1="mv", p_nom=9.0)
    n.add("StorageUnit", "b", bus="mv", p_nom=30.0, max_hours=9, carrier="battery")
    [store] = sampled_fleet(n).storage
    [most] = [mw for group, mw in store.limits if group.startswith("reach")]
    assert np.allclose(most, 10 / 0.95)
