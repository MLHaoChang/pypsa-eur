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
    stated_load_pf,
    stated_loads,
)
from gridspine.producers.campus import draft_campus, state_default_load_pf
from tests.gridspine.test_campus_hourly import solved_hub


def net(**loads):
    n = pypsa.Network(snapshots=pd.RangeIndex(3))
    n.add("Bus", "b", v_nom=20.0)
    for name, kw in loads.items():
        n.add("Load", name, bus="b", **kw)
    return n


def test_a_stated_demand_gives_the_power_factor():
    n = net(cooling={"p_set": 14.0, "q_set": 9.9})
    assert stated_load_pf(n) == {"cooling": pytest.approx(0.8165, abs=1e-4)}


def test_no_demand_anywhere_is_not_stated_and_one_makes_the_zeros_stated():
    assert not stated_loads(net(a={"p_set": 5.0}, b={"p_set": 5.0})).any()
    n = net(a={"p_set": 3.0, "q_set": 4.0}, b={"p_set": 5.0})
    assert stated_loads(n).all()
    assert stated_load_pf(n) == {"a": pytest.approx(0.6), "b": 1.0}


def test_a_zero_with_a_source_is_stated_and_survives_saving(tmp_path):
    n = net(a={"p_set": 5.0}, b={"p_set": 5.0}, c={"p_set": 5.0})
    n.loads[Q_SET_SOURCE] = ["user", "", " "]
    n.export_to_netcdf(str(tmp_path / "n.nc"))
    n = pypsa.Network(str(tmp_path / "n.nc"))
    assert stated_load_pf(n) == {"a": 1.0}


def test_a_profile_is_read_at_the_peak_hour_and_the_larger_demand_of_equal_peaks():
    n = net(a={"p_set": [4.0, 8.0, 8.0], "q_set": [9.0, 1.0, 6.0]}, idle={"q_set": 2.0})
    assert stated_load_pf(n) == {
        "a": pytest.approx(0.8)
    }  # 6 Mvar at 8 MW; the idle load has no MW


def test_a_leading_demand_is_negative():
    assert stated_load_pf(net(a={"p_set": 4.0, "q_set": -3.0})) == {
        "a": pytest.approx(-0.8)
    }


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
    assert u["pf"] == {"value": pytest.approx(0.8), "source": "user"}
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
    assert u["pf"] == {"value": 1.0, "source": "user"}
    assert [s for s in d.skipped if "leading" in s and u["pypsa_name"] in s]


def test_only_a_power_factor_takes_the_source_user():
    from gridspine.ingest.campus import build_campus
    from gridspine.schema.contracts import ContractError

    _, u, d = drafted(None)
    u["p_mw"]["source"] = "user"
    with pytest.raises(ContractError, match="p_mw has unknown source 'user'"):
        build_campus(d.spec)
