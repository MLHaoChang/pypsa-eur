# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
A reactive demand the project states on a load wins over the default (LOAD-PF-1, engine check E2-17 and E2-14).
The expected power factors are worked out by hand: cos(atan(Q / P)) at the peak MW.
"""

import math

import pandas as pd
import pypsa
import pytest

from gridspine.ingest.load_pf import (
    Q_SET_SOURCE,
    default_load_pf,
    refuse_infinite_mvar,
    stated_demands,
    stated_loads,
)
from gridspine.producers.campus import draft_campus, state_default_load_pf
from gridspine.schema.contracts import ContractError
from tests.gridspine.test_campus_hourly import solved_hub


def net(**loads):
    n = pypsa.Network(snapshots=pd.RangeIndex(3))
    n.add("Bus", "b", v_nom=20.0)
    for name, kw in loads.items():
        n.add("Load", name, bus="b", **kw)
    return n


def pfs(n):
    return stated_demands(n)["pf"].to_dict()


def test_a_stated_demand_gives_the_power_factor():
    n = net(cooling={"p_set": 14.0, "q_set": 9.9})
    assert pfs(n) == {"cooling": pytest.approx(0.8165, abs=1e-4)}


def test_a_demand_on_one_load_does_not_move_the_others():
    assert not stated_loads(net(a={"p_set": 5.0}, b={"p_set": 5.0})).any()
    n = net(a={"p_set": 3.0, "q_set": 4.0}, b={"p_set": 5.0})
    assert dict(stated_loads(n)) == {"a": True, "b": False}
    assert pfs(n) == {"a": pytest.approx(0.6)}


def test_a_zero_with_a_source_is_stated_and_survives_saving(tmp_path):
    n = net(a={"p_set": 5.0}, b={"p_set": 5.0}, c={"p_set": 5.0})
    n.loads[Q_SET_SOURCE] = ["user", "", " "]
    n.export_to_netcdf(str(tmp_path / "n.nc"))
    n = pypsa.Network(str(tmp_path / "n.nc"))
    assert pfs(n) == {"a": 1.0}


def test_a_profile_is_read_at_the_peak_hour_and_the_larger_demand_of_equal_peaks():
    n = net(a={"p_set": [4.0, 8.0, 8.0], "q_set": [9.0, 1.0, 6.0]}, idle={"q_set": 2.0})
    assert pfs(n) == {
        "a": pytest.approx(0.8)
    }  # 6 Mvar at 8 MW; the idle load has no MW


def test_a_leading_demand_is_negative():
    assert pfs(net(a={"p_set": 4.0, "q_set": -3.0})) == {"a": pytest.approx(-0.8)}


def drafted(q):
    n = solved_hub()
    (name,) = n.loads.index[n.loads.index.isin(_electric(n))]
    if q is not None:
        n.loads.loc[name, "q_set"] = q
    d = draft_campus(n)
    (u,) = (
        u for u in d.spec["campus"]["units"].values() if u.get("pypsa_name") == name
    )
    return n, u, d


def _electric(n):
    names = {u["pypsa_name"] for u in draft_campus(n).spec["campus"]["units"].values()}
    return [x for x in n.loads.index if x in names]


def test_the_draft_takes_the_stated_demand_and_no_default_replaces_it():
    _, plain, _ = drafted(None)
    assert plain["pf"] == {"value": default_load_pf(None), "source": "assumed"}
    p = plain["p_mw"]["value"]
    _, u, d = drafted(p * 0.75)  # tan = 0.75: power factor 0.8
    assert u["pf"] == {"value": pytest.approx(0.8), "source": "project"}
    assert not [x for x in d.skipped if "leading" in x or "does not follow" in x]
    u["load_kind"] = {"value": "it", "source": "template"}
    state_default_load_pf(d.spec["campus"]["units"])
    assert u["pf"]["value"] == pytest.approx(0.8)


def test_the_campus_solves_with_the_stated_mvar():
    from gridspine.ingest.campus import build_campus

    _, plain, _ = drafted(None)
    q = plain["p_mw"]["value"] * 0.75
    _, u, d = drafted(q)
    load = build_campus(d.spec).net.load
    assert load["q_mvar"].sum() == pytest.approx(q)
    assert math.isclose(load["p_mw"].sum(), u["p_mw"]["value"])


def test_a_leading_demand_is_drafted_at_one_and_named():
    _, u, d = drafted(-2.0)
    assert u["pf"] == {"value": 1.0, "source": "project"}
    (note,) = [x for x in d.skipped if "leading" in x]
    assert u["pypsa_name"] in note and "2 Mvar" in note


def test_mvar_that_do_not_follow_the_mw():
    """9.9 Mvar at 14 MW and at 7 MW; the hour at 1 MW is below a tenth of the peak and counts for nothing."""
    d = stated_demands(net(a={"p_set": [14.0, 7.0, 1.0], "q_set": 9.9})).loc["a"]
    assert d["pf"] == pytest.approx(0.8165, abs=1e-4)
    assert d["pf_lowest"] == pytest.approx(7 / math.hypot(7, 9.9))
    d = stated_demands(
        net(a={"p_set": [10.0, 8.0, 5.0], "q_set": [1.0, 6.0, 1.0]})
    ).loc["a"]
    assert d["pf_lowest"] == pytest.approx(0.8)
    assert d["pf"] == pytest.approx(10 / math.hypot(10, 1))
    even = stated_demands(net(a={"p_set": [10.0, 5.0, 2.0], "q_set": [7.5, 3.75, 1.5]}))
    assert even.at["a", "pf_lowest"] == pytest.approx(even.at["a", "pf"])


def test_rounding_is_no_demand_and_a_leading_hour_is_found_off_the_peak():
    n = net(
        a={"p_set": 10.0, "q_set": -0.009},
        b={"p_set": [10.0, 5.0, 5.0], "q_set": [2.0, -3.0, 0.0]},
    )
    d = stated_demands(n)
    assert (d.at["a", "pf"], d.at["a", "q_leading_mvar"]) == (1.0, 0.0)
    assert d.at["b", "q_leading_mvar"] == 3.0 and d.at["b", "pf"] > 0


def test_the_limits_themselves_do_not_count():
    """An hour at exactly a tenth of the peak, and a demand of exactly a thousandth of it."""
    d = stated_demands(net(a={"p_set": [16.0, 1.6, 1.6], "q_set": [12.0, 12.0, 0.0]}))
    assert d.at["a", "pf_lowest"] == pytest.approx(0.8)
    d = stated_demands(net(a={"p_set": 1000.0, "q_set": -1.0}))
    assert (d.at["a", "pf"], d.at["a", "q_leading_mvar"]) == (1.0, 0.0)


def test_the_draft_names_the_mvar_its_one_power_factor_leaves_out():
    n = solved_hub()
    (name,) = [x for x in n.loads.index if x in _electric(n)]
    p = n.get_switchable_as_dense("Load", "p_set")[name]
    n.loads_t.p_set[name] = [p.max(), *[p.max() / 2] * (len(p) - 1)]
    n.loads.loc[name, "q_set"] = p.max() * 0.75
    (note,) = [x for x in draft_campus(n).skipped if "does not follow" in x]
    assert name in note and f"{p.max() * 0.375:.3g} Mvar" in note


def test_load_growth_scales_the_mw_and_keeps_the_stated_power_factor():
    """A solve serves the grown load; the project's own Mvar were typed for the load without growth."""
    n = solved_hub()
    name = n.loads.index[0]
    p = n.get_switchable_as_dense("Load", "p_set")[name].astype(float)
    n.loads_t.q_set[name] = 0.75 * p  # power factor 0.8 in every hour
    before = _unit(draft_campus(n), name)
    n.loads_t.p[name] = 1.5 * p
    after = _unit(draft_campus(n), name)
    assert after["p_mw"]["value"] == pytest.approx(1.5 * p.max())
    assert before["pf"] == after["pf"] == {"value": pytest.approx(0.8), "source": "project"}


def _unit(draft, name):
    return next(u for u in draft.spec["campus"]["units"].values() if u.get("pypsa_name") == name)


def test_an_infinite_demand_is_refused_by_name():
    n = net(fine={"p_set": 5.0, "q_set": 1.0}, open={"p_set": 5.0})
    refuse_infinite_mvar(n)
    n.add("Load", "odd", bus="b", p_set=5.0, q_set=[0.0, -math.inf, 1.0])
    with pytest.raises(ContractError, match="load odd is infinite"):
        refuse_infinite_mvar(n)
    n.loads.at["odd", "active"] = False
    refuse_infinite_mvar(n)
    n.loads.at["odd", "active"] = True
    n.add("Bus", "h2", carrier="H2")
    n.loads.at["odd", "bus"] = "h2"  # no reactive power there
    refuse_infinite_mvar(n)


def test_the_draft_refuses_an_infinite_demand():
    with pytest.raises(ContractError, match="is infinite; correct it in the project"):
        drafted(math.inf)
