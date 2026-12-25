# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
A reactive demand the project states on a load wins over the default (LOAD-PF-1, engine check E2-17 and E2-14).
The expected power factors are worked out by hand: cos(atan(Q / P)) at the peak MW.
"""

import hashlib
import json
import math

import pandas as pd
import pypsa
import pytest
import yaml

from gridspine.drivers.campus_study import CAMPUS_MANIFEST, CAMPUS_YAML, prepare_campus
from gridspine.ingest.load_pf import (
    Q_SET_SOURCE,
    default_load_pf,
    load_mvar,
    pf_on_loads,
    refuse_unusable_demand,
    stated_demands,
    stated_loads,
    with_project_pf,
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
    refuse_unusable_demand(n)
    n.add("Load", "odd", bus="b", p_set=5.0, q_set=[0.0, -math.inf, 1.0])
    with pytest.raises(ContractError, match="load odd is infinite"):
        refuse_unusable_demand(n)
    n.loads.at["odd", "active"] = False
    refuse_unusable_demand(n)
    n.loads.at["odd", "active"] = True
    n.add("Bus", "h2", carrier="H2")
    n.loads.at["odd", "bus"] = "h2"  # no reactive power there
    refuse_unusable_demand(n)


def test_the_draft_refuses_an_infinite_demand():
    with pytest.raises(ContractError, match="is infinite; correct it in the project"):
        drafted(math.inf)


def basis(n, campus=None, imported=(), **kw):
    q, table = load_mvar(n, campus=campus, imported=imported, **kw)
    (row,) = table.to_dict("records")
    return row, q[row["load"]].tolist()


def test_the_order_of_what_counts_for_a_load():
    """LOAD-PF-3 to -5. 10 MW at 0.9 draw 4.843 Mvar, at 0.95 3.287 and at 0.82 6.980."""
    campus = pd.DataFrame({"pf": [0.82], "typed": [True], "kind": [None]}, index=["a"])
    mw = {"p_set": [10.0, 5.0, 0.0]}

    def of(campus=None, imported=(), **load):
        row, q = basis(net(a={**mw, **load}), campus, imported)
        return row["source"], round(row["pf"], 4), [round(x, 3) for x in q]

    assert of() == ("assumed", 0.95, [3.287, 1.643, 0.0])
    assert of(load_pf=math.nan) == of()                                   # empty, or cleared again
    assert of(load_pf=0.9) == ("load", 0.9, [4.843, 2.422, 0.0])          # with a plain 0 Mvar
    assert of(load_pf=1.0) == ("load", 1.0, [0.0, 0.0, 0.0])
    assert of(load_pf=0.9, q_set=2.0)[::2] == ("project", [2.0, 2.0, 2.0])
    assert of(load_pf=0.9, q_set=[0.0, 0.0, 1.0])[::2] == ("project", [0.0, 0.0, 1.0])
    assert of(imported=["a"]) == ("project", 1.0, [0.0, 0.0, 0.0])
    assert of(imported=["a"], load_pf=0.9) == ("load", 0.9, [4.843, 2.422, 0.0])
    assert of(campus) == ("campus file", 0.82, [6.98, 3.49, 0.0])
    assert of(campus, load_pf=0.9) == ("load", 0.9, [4.843, 2.422, 0.0])


def test_the_numbers_that_do_not_count_are_kept_beside_the_one_that_does():
    campus = pd.DataFrame({"pf": [0.82], "typed": [True], "kind": [None]}, index=["a"])
    row, _ = basis(net(a={"p_set": 10.0, "load_pf": 0.9}), campus, ["a"])
    assert (row["pf_campus_file"], row["file_zero"]) == (0.82, True) and math.isnan(row["pf_load"])
    row, _ = basis(net(a={"p_set": 10.0, "q_set": 1.0, "load_pf": 0.9}))
    assert (row["pf_load"], row["file_zero"]) == (0.9, False)
    row, _ = basis(net(a={"p_set": 10.0, "load_pf": 0.9}))
    assert not row["file_zero"]  # a 0 nobody stated
    row, q = basis(net(a={"p_set": 10.0, "load_pf": 0.9}), None, ["a"], card=False)
    assert (row["source"], row["pf"], q) == ("project", 1.0, [0.0] * 3)


@pytest.mark.parametrize("bad", [0.0, -0.9, 1.01, math.inf])
def test_a_power_factor_no_load_can_have_is_refused_by_name_and_never_used(bad):
    n = net(a={"p_set": 10.0, "load_pf": bad}, b={"p_set": 10.0})
    assert load_mvar(n)[1]["source"].tolist() == ["assumed", "assumed"]
    with pytest.raises(ContractError, match="power factor of load a must be above 0 and up to 1"):
        refuse_unusable_demand(n)


def test_the_draft_takes_a_typed_power_factor_as_the_projects():
    n = solved_hub()
    (name,) = n.loads.index[n.loads.index.isin(_electric(n))]
    n.loads["load_pf"] = pd.Series({name: 0.9})
    d = draft_campus(n)
    (u,) = (u for u in d.spec["campus"]["units"].values() if u.get("pypsa_name") == name)
    assert u["pf"] == {"value": 0.9, "source": "project"}


def test_the_study_counts_the_number_on_the_load_before_the_campus_files():
    unit = {"kind": "load", "pypsa_name": "a", "pf": {"value": 0.82, "source": "user"}}
    spec = {"campus": {"f_hz": 50, "units": {"A1": unit, "A2": dict(unit), "B": {**unit, "pypsa_name": "b"}, "G": {"kind": "pv"}}}}
    n = net(a={"p_set": 10.0, "load_pf": 0.9}, b={"p_set": 10.0, "q_set": 1.0, "load_pf": 0.9})
    out = with_project_pf(spec, pf_on_loads(n))
    assert {k: u.get("pf") for k, u in out["campus"]["units"].items()} == {
        "A1": {"value": 0.9, "source": "project"}, "A2": {"value": 0.9, "source": "project"},
        "B": {"value": 0.82, "source": "user"}, "G": None}
    assert unit["pf"]["value"] == 0.82 and out["campus"]["f_hz"] == 50
    assert with_project_pf(spec, pf_on_loads(net(a={"p_set": 10.0}))) is spec
    # only a load's units: a unit of another kind with the same name keeps its own
    other = {"campus": {"units": {"G": {**unit, "kind": "pv"}}}}
    assert with_project_pf(other, pf_on_loads(n)) is other


def test_a_typed_power_factor_states_its_mvar_at_the_peak():
    row = stated_demands(net(a={"p_set": [4.0, 10.0, 7.0], "load_pf": 0.8})).loc["a"]
    assert row.to_dict() == pytest.approx(  # 0.8: 3 Mvar for every 4 MW
        {"p_mw": 10.0, "q_mvar": 7.5, "pf": 0.8, "pf_lowest": 0.8, "q_leading_mvar": 0.0})


@pytest.mark.parametrize("empty", ["", None, math.nan])
def test_an_empty_field_is_no_number_in_any_form(empty):
    n = net(a={"p_set": 10.0})
    n.loads["load_pf"] = pd.Series({"a": empty}, dtype=object)
    refuse_unusable_demand(n)
    assert load_mvar(n)[1].set_index("load").at["a", "source"] == "assumed"


def test_a_prepared_run_holds_the_number_on_the_load_and_is_held_to_the_stored_file(tmp_path):
    n = solved_hub()
    (name,) = n.loads.index[n.loads.index.isin(_electric(n))]
    spec = draft_campus(n).spec
    (uid,) = (k for k, u in spec["campus"]["units"].items() if u.get("pypsa_name") == name)
    spec["campus"]["units"][uid]["pf"] = {"value": 0.82, "source": "user"}
    n.loads["load_pf"] = pd.Series({name: 0.9})
    n.export_to_netcdf(str(tmp_path / "n.nc"))
    prepare_campus(tmp_path / "run", spec, tmp_path / "n.nc")
    ran = yaml.safe_load((tmp_path / "run" / CAMPUS_YAML).read_text())
    assert ran["campus"]["units"][uid]["pf"] == {"value": 0.9, "source": "project"}
    stored = hashlib.sha256(yaml.safe_dump(spec, sort_keys=False).encode()).hexdigest()
    assert json.loads((tmp_path / "run" / CAMPUS_MANIFEST).read_text())["campus_sha256"] == stored


@pytest.mark.parametrize("before", [{"load_pf": 1.0}, {"load_pf": 0.7}, {"q_set": 1.0}])
def test_a_number_the_project_no_longer_gives_leaves_the_study(tmp_path, before):
    """Drafted, then cleared: the run counts the load as a fresh draft does."""
    n = solved_hub()
    (name,) = n.loads.index[n.loads.index.isin(_electric(n))]
    fresh = draft_campus(n).spec
    for col, value in before.items():
        n.loads[col] = pd.Series({name: value}).reindex(n.loads.index)
    spec = draft_campus(n).spec
    (uid,) = (k for k, u in spec["campus"]["units"].items() if u.get("pypsa_name") == name)
    assert spec["campus"]["units"][uid]["pf"]["source"] == "project"
    for col in before:
        n.loads[col] = 0.0 if col == "q_set" else math.nan
    n.export_to_netcdf(str(tmp_path / "n.nc"))

    def ran(spec):
        prepare_campus(tmp_path / "run", spec, tmp_path / "n.nc")
        return yaml.safe_load((tmp_path / "run" / CAMPUS_YAML).read_text())["campus"]["units"][uid]["pf"]

    assert ran(spec) == ran(fresh) == {"value": 0.95, "source": "assumed"}
    spec["campus"]["units"][uid]["load_kind"] = {"value": "it", "source": "user"}
    assert ran(spec) == {"value": 0.98, "source": "assumed"}
    spec["campus"]["units"][uid]["pf"] = {"value": 0.7, "source": "user"}
    assert ran(spec) == {"value": 0.7, "source": "user"}


@pytest.mark.parametrize("column, value, says", [("q_set", math.inf, "is infinite"), ("load_pf", 1.2, "above 0 and up to 1")])
def test_the_run_refuses_a_demand_that_became_unusable_after_the_draft(tmp_path, column, value, says):
    n = solved_hub()
    spec = draft_campus(n).spec
    name = n.loads.index[n.loads.index.isin(_electric(n))][0]
    n.loads[column] = pd.Series({name: value}).reindex(n.loads.index)
    n.export_to_netcdf(str(tmp_path / "n.nc"))
    with pytest.raises(ContractError, match=says):
        prepare_campus(tmp_path / "run", spec, tmp_path / "n.nc")
