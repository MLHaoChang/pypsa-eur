# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
The investment buys no cable that the equipment schedule rejects (engine check E2-10): both choose by one rule, on the
current a cable carries as laid.
"""

import math
import re
import types

import pandas as pd
import pytest
import yaml

from gridspine.drivers.campus_study import (
    INVESTED_YAML,
    draft_from_project,
    invest_campus,
    prepare_campus,
    rank_campus,
)
from gridspine.static import campus_invest as CI
from gridspine.static.campus_flow import SizingCriteria
from gridspine.static.campus_invest import select_assets
from gridspine.static.campus_milp import select_assets_milp
from gridspine.static.campus_ratings import (
    CableAssumptions,
    cable_checks,
    choose_cable,
    thermal_current,
)
from gridspine.templates.campus_assets import DEFAULT_PATH, load_asset_library
from tests.gridspine.test_campus import campus_spec, t
from tests.gridspine.test_campus_hourly import solved_hub
from tests.gridspine.test_campus_invest import (
    H7,
    PROFILE,
    WIDE,
    cable,
    hourly,
    library,
    row,
    tr,
)
from tests.gridspine.test_campus_milp import joint_case

MARGIN = SizingCriteria(margin=0.2)


def _library(tmp_path, *cables):
    entries = []
    for name, i_ka, mm2, price in cables:
        e = cable(name, i_ka, price, r=0.06)
        entries.append({**e, "cross_section_mm2": t(float(mm2))})
    return library(tmp_path, transformers=[tr("T63", 63.0, 1.0e6)], cables=entries)


#: CB1 carries 1.32 kA at H7, 1.59 kA with the margin: 1.98 kA of rated current at 80 %.
THREE = (
    ("C400", 0.7, 400, 150e3),
    ("C630", 0.95, 630, 200e3),
    ("C800", 1.1, 800, 260e3),
)


def _bought(tmp_path, *cables, select=select_assets, motors_kw=0.0, **kw):
    """``motors_kw``: the load's motors in total; None states none, so that they may be the whole load."""
    table, sel = hourly((2030, 7, H7, {}))
    spec = campus_spec()
    if motors_kw is not None:
        spec["campus"]["units"]["DC_LOAD"]["motors_total_kw"] = t(motors_kw)
    return select(
        spec,
        table,
        sel,
        _library(tmp_path, *cables),
        WIDE,
        PROFILE,
        MARGIN,
        **kw,
    )


@pytest.mark.parametrize("i_ka", [0.3, 0.45, 1.0])
def test_both_parts_name_the_same_cable_of_the_shipped_library(i_ka):
    lib = load_asset_library()
    target = {"cable": "X", "i_ka": i_ka, "kv": 20.0, "length_km": 1.0, "ith_ka": 10.0}
    bought = CI._cable_candidates(lib, target, MARGIN, 50, CableAssumptions())
    chosen = choose_cable(
        lib, vn_kv=20.0, length_km=1.0, i_ka=i_ka, ith_ka=10.0, margin=0.2
    )
    if chosen["chosen_id"] is None:
        assert bought == [] and i_ka == 1.0
    else:
        assert bought[0].items == (("cable", chosen["chosen_id"], chosen["runs"]),)


@pytest.mark.parametrize("select", [select_assets, select_assets_milp])
def test_a_bought_cable_carries_the_current_as_laid(tmp_path, select):
    out = _bought(tmp_path, *THREE, select=select)
    got = row(out, "cable CB1")
    # at the rated current 2 x C630 would do; as laid 2 x 0.76 carries the 1.32 kA, but not with the margin, 3 x 0.56 of C400 does
    assert (got["library_id"], got["units"]) == ("C400", 3)
    cb = out["spec"]["campus"]["cables"]["CB1"]
    assert cb["max_i_ka"] == {"value": pytest.approx(0.56), "source": "assumed"}
    loading = out["compliance"].set_index("check").loc["cable_loading"]
    assert loading["status_with_measures"] == "pass"


@pytest.mark.parametrize("select", [select_assets, select_assets_milp])
def test_without_derating_the_library_s_current_counts_as_it_is(tmp_path, select):
    out = _bought(
        tmp_path, *THREE, select=select, cables=CableAssumptions(derating=1.0)
    )
    got = row(out, "cable CB1")
    assert (got["library_id"], got["units"]) == ("C630", 2)
    assert out["spec"]["campus"]["cables"]["CB1"]["max_i_ka"]["value"] == 0.95


def test_a_cable_that_only_carries_its_rated_current_leaves_the_need_open(tmp_path):
    out = _bought(tmp_path, ("C400", 0.6, 400, 150e3))
    assert row(out, "cable CB1")["status"] == "unresolved"
    (reason,) = [u["reason"] for u in out["unresolved"] if u["need"] == "cable CB1"]
    assert "at 80% of its rated current as laid" in reason


def test_a_section_that_does_not_withstand_the_short_circuit_is_not_bought(tmp_path):
    thin = ("THIN", 0.7, 50, 10e3)
    assert row(_bought(tmp_path, thin, *THREE), "cable CB1")["library_id"] == "C400"
    # a fault cleared at once heats nothing: the thin one is then the cheapest
    quick = _bought(tmp_path, thin, *THREE, cables=CableAssumptions(t_clear_s=0.01))
    assert row(quick, "cable CB1")["library_id"] == "THIN"


@pytest.mark.parametrize("select", [select_assets, select_assets_milp])
def test_a_cable_is_bought_for_the_whole_load_as_motors_and_says_what_less_would_do(
    tmp_path, select
):
    """As the equipment schedule chooses it. 400 mm2 stands the fault of the stated motors alone."""
    out = _bought(tmp_path, *THREE, select=select, motors_kw=None)
    got = row(out, "cable CB1")
    assert (got["library_id"], got["units"], got["status"]) == ("C800", 2, "chosen")
    # 2 x 260,000 against 3 x 150,000 EUR/km over the cable's length
    less = (520e3 - 450e3) * got["length_km"]
    assert (
        f"with the stated motors alone 3 x C400 would do, EUR {less:,.0f} less. To settle it"
        in got["reason"]
    )
    ends = out["short_circuit"].set_index("bus").loc[["MV1", "MV2"]]
    needs = {
        c: 1e3
        / 94.0
        * max(
            thermal_current(
                float(r[f"ikss_max{c}_ka"]), float(r[f"ip_max{c}_ka"]), 50, 1.0
            )
            for _, r in ends.iterrows()
        )
        for c in ("", "_high")
    }
    assert needs[""] < 400 < needs["_high"] < 800


def test_a_cable_that_stands_both_ends_says_nothing_of_motors(tmp_path):
    big = ("C900", 0.7, 900, 150e3)
    out = _bought(tmp_path, big, motors_kw=None)
    assert row(out, "cable CB1")["library_id"] == "C900"
    assert "motors" not in row(out, "cable CB1")["reason"]


@pytest.mark.parametrize(
    "high, stated, says", [(10.0, 10.0, False), (60.0, 10.0, True), (60.0, 60.0, False)]
)
def test_only_the_motors_are_named_as_the_reason_for_a_dearer_cable(
    tmp_path, monkeypatch, high, stated, says
):
    """The joint optimisation can choose a dearer one for another reason, and there can be no cable at all."""
    lib = _library(tmp_path, *THREE)
    monkeypatch.setattr(
        CI, "_cable_ith", lambda *a, stated=False: ends[1] if stated else ends[0]
    )
    ends = high, stated
    study = types.SimpleNamespace(
        line=pd.DataFrame({"cable": ["CB1"], "i_ka": [1.32]}),
        campus=types.SimpleNamespace(net=types.SimpleNamespace(f_hz=50.0)),
    )
    target = {
        "cable": "CB1",
        "i_ka": 1.32,
        "kv": 20.0,
        "length_km": 1.0,
        "ith_ka": high,
    }
    need = CI.Need("cable CB1", "cable", target, [], 2030)
    dear = CI._cable_candidates(
        lib, {**target, "ith_ka": 10.0}, MARGIN, 50, CableAssumptions()
    )[-1]
    by_id = {e["id"]: e for e in lib["cables"]}
    said = CI._smaller_cable(need, dear, study, lib, by_id, MARGIN, CableAssumptions())
    assert ("with the stated motors alone 3 x C400 would do" in said) == says
    assert says or said == ""


def test_the_recheck_after_the_purchases_counts_the_whole_load_as_motors_too(tmp_path):
    """The bought transformers raise both ends: a section that stands only the lower one is not kept."""
    out = _bought(tmp_path, *THREE, motors_kw=None)
    after = max(
        thermal_current(float(r.ikss_max_high_ka), float(r.ip_max_high_ka), 50, 1.0)
        for r in out["short_circuit"].itertuples()
        if str(r.bus) in ("MV1", "MV2")
    )
    edge = ("EDGE", 0.7, math.floor(after * 1e3 / 94.0) - 1, 100e3)
    need = row(_bought(tmp_path, edge, motors_kw=None), "cable CB1")
    assert (
        need["status"] == "unresolved"
        and "of its short-circuit withstand" in need["reason"]
    )
    assert (
        row(_bought(tmp_path, edge, *THREE, motors_kw=None), "cable CB1")["library_id"]
        == "C800"
    )


def test_the_voltage_drop_counts(tmp_path):
    out = _bought(tmp_path, *THREE, cables=CableAssumptions(vd_limit_pct=0.01))
    assert row(out, "cable CB1")["status"] == "unresolved"


@pytest.mark.parametrize("select", [select_assets, select_assets_milp])
def test_the_withstand_is_checked_again_at_the_fault_levels_after_the_purchases(
    tmp_path, select
):
    """The bought 63 MVA transformers raise the fault level at MV1 above what the 40 MVA ones gave the choice."""
    out = _bought(tmp_path, *THREE)
    sc = out["short_circuit"]
    after = max(
        thermal_current(float(r.ikss_max_ka), float(r.ip_max_ka), 50, 1.0)
        for r in sc.itertuples()
        if str(r.bus) in ("MV1", "MV2")
    )
    s_after = after * 1e3 / 94.0
    edge = ("EDGE", 0.7, math.floor(s_after) - 1, 100e3)
    out = _bought(tmp_path, edge, *THREE, select=select)
    assert row(out, "cable CB1")["library_id"] == "C400"
    if (
        select is select_assets
    ):  # with nothing larger to go to, the need says why in plain words
        need = row(_bought(tmp_path, edge), "cable CB1")
        assert need["status"] == "unresolved"
        assert re.fullmatch(
            r"the chosen cable no longer passes: CB1, \d x EDGE, uses 10\d\.\d % of its short-circuit withstand; "
            r"no further candidate in the library",
            need["reason"],
        )


@pytest.mark.parametrize(
    "use, by_current",
    [
        ({"ampacity": 1.2, "voltage drop": 0.5, CI.WITHSTAND: 0.5}, 1),
        ({"ampacity": 0.9, "voltage drop": 1.2, CI.WITHSTAND: 0.5}, 1),
        ({"ampacity": 1.1, "voltage drop": 0.5, CI.WITHSTAND: 1.3}, 1),
        ({"ampacity": 1.0, "voltage drop": 1.0, CI.WITHSTAND: 1.3}, 0),
    ],
)
def test_the_re_check_tells_a_current_that_is_too_large_from_a_fault_level(
    tmp_path, monkeypatch, use, by_current
):
    """The joint choice adds an hour for a current; a fault level has none."""
    seen, real = [], CI._failures

    def failures(*args):
        with monkeypatch.context() as m:
            m.setattr(CI, "cable_checks", lambda *a, **kw: use)
            out = real(*args)
        seen.extend(f[3] for f in out if f[1] == "cable_rule")
        return out

    monkeypatch.setattr(CI, "_failures", failures)
    _bought(tmp_path, *THREE)
    assert seen and set(seen) == {by_current}


def test_a_failed_check_reads_as_before_and_the_cable_rule_as_a_sentence():
    assert (
        CI._finding("cable_loading", "CB1: loading up to 120 %")
        == "cable_loading: CB1: loading up to 120 %"
    )
    assert CI._finding("cable_rule", "a sentence") == "a sentence"
    checks = cable_checks(
        load_asset_library()["cables"][0], 1, 0.1, 1.0, 20.0, 10.0, 0.2
    )
    assert set(CI._CABLE_LIMIT) == {k for k in checks if not k.startswith("_")}


@pytest.mark.parametrize("select", [select_assets, select_assets_milp])
def test_a_cable_without_a_fault_level_says_so(tmp_path, monkeypatch, select):
    assert row(_bought(tmp_path, *THREE, select=select), "cable CB1")["reason"] == ""
    monkeypatch.setattr(CI, "_cable_ith", lambda *a, **kw: math.nan)
    need = row(_bought(tmp_path, *THREE, select=select), "cable CB1")
    assert (need["status"], need["reason"]) == ("chosen", CI.NO_WITHSTAND)
    spec = campus_spec()
    spec["campus"]["cables"]["CB1"]["existing"] = True
    table, sel = hourly((2030, 7, H7, {}))
    library = _library(tmp_path, *THREE)
    out = select(spec, table, sel, library, WIDE, PROFILE, MARGIN)
    need = row(out, "cable CB1")
    assert need["action"] == "replace"
    assert need["reason"].startswith("replaces CB1") and need["reason"].endswith(
        f"; {CI.NO_WITHSTAND}"
    )


def test_the_joint_optimisation_leaves_only_the_current_to_its_own_check(tmp_path):
    """Its linear model weighs the current; the voltage drop and the withstand it does not know."""
    lib = _library(tmp_path, ("THIN", 0.7, 50, 10e3), *THREE)
    target = {"cable": "CB1", "i_ka": 5.0, "kv": 20.0, "length_km": 1.0, "ith_ka": 15.0}
    need = CI.Need("cable CB1", "cable", target, [], 2030)
    offered = CI.open_candidates(need, lib, {}, MARGIN, 50)
    assert CI._cable_candidates(lib, target, MARGIN, 50, CableAssumptions()) == []
    assert {c.items[0][1] for c in offered} == {"C400", "C630", "C800"}


def test_a_cable_of_the_project_keeps_the_current_it_states(tmp_path):
    table, sel = hourly((2030, 7, H7, {}))
    spec = campus_spec()
    spec["campus"]["cables"]["CB1"]["max_i_ka"] = t(1.7)
    out = select_assets(
        spec, table, sel, _library(tmp_path, *THREE), WIDE, PROFILE, MARGIN
    )
    inv = out[
        "investment"
    ]  # nothing is bought for it: its only row says that it is not costed
    assert inv.loc[inv["need"] == "cable CB1", "status"].tolist() == ["not_costed"]
    assert out["spec"]["campus"]["cables"]["CB1"]["max_i_ka"] == t(1.7)


def test_the_joint_choice_carries_the_share_it_was_given(tmp_path):
    """
    The joint optimisation wins here with the dearer transformer, so the campus file is its own, not the
    least-cost one's.
    """
    spec, table, sel, path, req = joint_case(tmp_path)
    spec["campus"]["cables"]["CB1"]["max_i_ka"] = t(0.5)
    lib = path if isinstance(path, dict) else yaml.safe_load(open(path).read())
    lib["cables"] = [cable("WIDE", 1.6, 100e3, r=0.0754, x=0.11, c=330.0)]
    out = select_assets_milp(
        spec, table, sel, lib, req, PROFILE, cables=CableAssumptions(derating=0.9)
    )
    assert out["fallback"] is None
    assert row(out, "transformer TR1")["library_id"] == "T_B"
    assert row(out, "cable CB1")["library_id"] == "WIDE"
    cb = out["spec"]["campus"]["cables"]["CB1"]
    assert cb["max_i_ka"]["value"] == pytest.approx(1.6 * 0.9)


@pytest.mark.parametrize("share", [0.8, 0.95])
def test_the_run_buys_at_the_share_of_the_study(tmp_path, share):
    """From the run folder to the invested campus file: the share is not lost on the way to the choice."""
    project = tmp_path / "network.nc"
    solved_hub(periods=[2030, 2040]).export_to_netcdf(str(project))
    spec = draft_from_project(project).spec
    c = spec["campus"]
    c["buses"]["HALL"] = {"vn_kv": 20.0}
    c["units"]["DC_LOAD"]["bus"] = "HALL"
    c["cables"] = {
        "CB1": {
            "from_bus": "MV", "to_bus": "HALL", "length_km": t(0.5),
            "r_ohm_per_km": t(0.1), "x_ohm_per_km": t(0.1),
            "c_nf_per_km": t(300.0), "max_i_ka": t(0.5),
        }
    }  # fmt: skip
    run = tmp_path / "run"
    prepare_campus(run, spec, project)
    rank_campus(run, k=1)
    lib = yaml.safe_load(DEFAULT_PATH.read_text())
    lib["cables"].append(cable("WIDE", 2.0, 100e3))
    path = tmp_path / "assets.yaml"
    path.write_text(yaml.safe_dump(lib))
    given = {} if share == 0.8 else {"cables": CableAssumptions(derating=share)}
    bought = row(invest_campus(run, library=path, **given), "cable CB1")
    assert (bought["library_id"], bought["status"]) == ("WIDE", "chosen")
    written = yaml.safe_load((run / INVESTED_YAML).read_text())["campus"]["cables"]
    assert written["CB1"]["max_i_ka"]["value"] == pytest.approx(2.0 * share)
