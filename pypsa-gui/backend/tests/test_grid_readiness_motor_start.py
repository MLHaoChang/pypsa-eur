"""The motor-start rows of the grid-readiness scorecard (grid-to-process issue 18): one row per process unit, the
voltage change its motor's start causes at the PoC (``gridspine.static.motor_start``), judged on the profile's
rapid-voltage-change limit. Hand values in each test."""
from __future__ import annotations

import json
import math

import pandas as pd
import pypsa
import pytest

from services.adequacy import grid_readiness as G
from tests.test_grid_readiness import PROFILE, _project, _rows

# 2000 kW at 6 × rated, eta · pf_rated 0.85, start pf 0.30: Q_start = 6 · 2.352941 · 0.953939 = 13.467372 Mvar.
Q_DOL = 13.467372


def _site(kw=2000.0, method="dol", sk=150.0):
    """The fixture: one PoC at 150 MVA (110 kV) feeding one process unit, a mill motor."""
    n = pypsa.Network()
    n.add("Bus", "grid", v_nom=110.0)
    n.add("Bus", "mv", v_nom=20.0)
    n.add("Bus", "ore", carrier="ore")
    n.add("Link", "grid_import", bus0="grid", bus1="mv", p_nom=60.0)
    n.add("Link", "mill", bus0="mv", bus1="ore", p_nom=5.0)
    n.buses["eh_poc"] = [True, False, False]
    n.buses["eh_sk_mva"] = [sk, math.nan, math.nan]
    n.links["eh_process"] = [False, True]
    n.links["motor_kw"] = [math.nan, kw]
    n.links["start_method"] = ["", method]
    return n


def _row(d, n, unit="mill"):
    return _rows(G.grid_readiness(d, n, PROFILE))[f"motor_start:{unit}"]


def test_a_dol_start_warns_and_a_vfd_start_passes_by_hand(tmp_path):
    dol = _row(tmp_path, _site(method="dol"))
    # 13.467372 / (150 / 1.1) · 100 = 9.876076 % > the demo 3 %.
    assert dol["project_value"] == pytest.approx(9.8761, abs=1e-4) and dol["limit"] == 3.0
    assert dol["verdict"] == "warn" and dol["unit"] == "% of nominal" and dol["section"] == "assets"
    assert dol["motor_start"]["sk_case"] == "entered" and dol["motor_start"]["c"] == 1.1
    assert "planning level, not an emission limit allocated to this installation" in dol["source"]
    assert "Q_gfm 0 (conservative)" in dol["note"] and "entered S_k'' 150 MVA / c_max 1.1" in dol["note"]
    assert dol["target"] == {**dol["target"], "component": "Link", "entity": "mill", "field": "start_method"}
    assert dol["rule"]["comparator"] == "<=" and dol["assumed"] is True
    # 2.352941 · 0.312250 / 136.3636 · 100 = 0.538784 %.
    vfd = _row(tmp_path, _site(method="vfd"))
    assert vfd["project_value"] == pytest.approx(0.5388, abs=1e-4) and vfd["verdict"] == "pass"


def test_the_campus_minimum_case_is_used_when_the_poc_has_one(tmp_path):
    (tmp_path / "campus_electrical").mkdir()
    (tmp_path / "campus_electrical" / "campus_input.yaml").write_text(json.dumps(
        {"campus": {"pcc": {"bus": "PCC", "pypsa_name": "grid", "vn_kv": 110.0, "sk_min_mva": 120.0,
                            "sk_max_mva": 150.0}}}))
    row = _row(tmp_path, _site())
    # 13.467372 / (120 / 1.0) · 100 = 11.222810 %.
    assert row["motor_start"]["sk_case"] == "min" and row["motor_start"]["c"] == 1.0
    assert row["project_value"] == pytest.approx(11.2228, abs=1e-4)
    assert "minimum case s_k''min 120 mva" in row["note"].lower() and "entered" not in row["note"]


def test_a_campus_minimum_copied_from_the_bus_is_not_a_minimum_case(tmp_path):
    (tmp_path / "campus_electrical").mkdir()
    (tmp_path / "campus_electrical" / "campus_input.yaml").write_text(json.dumps(
        {"campus": {"pcc": {"bus": "PCC", "pypsa_name": "grid", "vn_kv": 110.0, "sk_min_mva": 150.0}}}))
    assert _row(tmp_path, _site())["motor_start"]["sk_case"] == "entered"


@pytest.mark.parametrize("kw, method, field, note", [
    (math.nan, "", "motor_kw", "no input: Motor rating and Start method not set"),
    (2000.0, "", "start_method", "no input: Start method not set"),
    (math.nan, "vfd", "motor_kw", "no input: Motor rating not set")])
def test_a_unit_with_no_motor_fields_is_unknown_not_pass(tmp_path, kw, method, field, note):
    row = _row(tmp_path, _site(kw=kw, method=method))
    assert row["verdict"] == "unknown" and row["project_value"] is None and row["note"] == note[0].upper() + note[1:] + "."
    assert row["target"]["entity"] == "mill" and row["target"]["field"] == field


def test_a_unit_without_the_motor_columns_is_unknown(tmp_path):
    n = _site()
    n.links = n.links.drop(columns=["motor_kw", "start_method"])
    assert _row(tmp_path, n)["verdict"] == "unknown"


def test_no_fault_level_is_unknown(tmp_path):
    row = _row(tmp_path, _site(sk=math.nan))
    assert row["verdict"] == "unknown" and row["note"] == "No short-circuit level at the point of connection."
    assert row["target"]["field"] == "eh_sk_mva"


def test_a_malformed_stored_start_method_reads_unknown_on_its_row(tmp_path):
    row = _row(tmp_path, _site(method="star-delta"))
    assert row["verdict"] == "unknown" and "star-delta" in row["note"]


def test_a_start_current_multiple_of_zero_reads_unknown_never_pass(tmp_path):
    n = _site(method="dol")
    n.links["i_start_pu"] = [math.nan, 0.0]
    row = _row(tmp_path, n)
    assert row["verdict"] == "unknown" and row["project_value"] is None
    assert "Start current multiple must be above 0" in row["note"]


def test_the_gui_and_gridspine_start_methods_are_equal():
    from gridspine.static.motor_start import START_METHODS
    from models.process_unit import START_METHODS as GUI_START_METHODS

    assert GUI_START_METHODS == START_METHODS


def test_one_row_per_process_unit(tmp_path):
    n = _site()
    n.add("Link", "kiln", bus0="mv", bus1="ore", p_nom=1.0)
    n.links.loc["kiln", ["eh_process", "motor_kw", "start_method"]] = [True, 500.0, "soft"]
    ids = [r["id"] for r in G.grid_readiness(tmp_path, n, PROFILE)["rows"] if r["id"].startswith("motor_start")]
    assert ids == ["motor_start:mill", "motor_start:kiln"]


def test_no_process_unit_is_one_unknown_row(tmp_path):
    d, n = _project(tmp_path, "eh_datacenter")
    rows = [r for r in G.grid_readiness(d, n, PROFILE)["rows"] if r["id"].startswith("motor_start")]
    assert [r["id"] for r in rows] == ["motor_start"] and rows[0]["verdict"] == "unknown"
    assert rows[0]["note"].startswith("No process unit on this project")


def test_the_grid_forming_battery_supplies_q_gfm(tmp_path):
    d, n = _project(tmp_path, "eh_datacenter")
    sk = G._poc_sk_mva(n)
    n.add("Bus", "ore", carrier="ore")
    bus0 = n.links.at[n.links.index[0], "bus1"]
    n.add("Link", "mill", bus0=bus0, bus1="ore", p_nom=5.0)
    n.links["eh_process"] = [name == "mill" for name in n.links.index]
    n.links["motor_kw"] = [2000.0 if name == "mill" else math.nan for name in n.links.index]
    n.links["start_method"] = ["dol" if name == "mill" else "" for name in n.links.index]
    # bess_new (gfm_droop) is extendable and unsized: it cannot be stated, so it counts zero and says so.
    row = _row(d, n)
    assert row["motor_start"]["q_gfm_mvar"] == 0.0 and "bess_new counted zero" in row["note"]
    assert row["project_value"] == pytest.approx(Q_DOL / (sk / 1.1) * 100, abs=1e-4)
    n.storage_units.at["bess_new", "p_nom_extendable"] = False
    n.storage_units.at["bess_new", "p_nom"] = 10.0
    row = _row(d, n)
    q = 10.0 * math.tan(math.acos(0.95))                  # 3.286841 Mvar at the battery's rated pf
    assert row["motor_start"]["q_gfm_mvar"] == pytest.approx(q, rel=1e-9)
    assert row["project_value"] == pytest.approx((Q_DOL - q) / (sk / 1.1) * 100, abs=1e-4)
    assert f"Q_gfm {q:.4g} Mvar (bess_new" in row["note"] and "conservative" not in row["note"]
    # Integrated design, issue 28: the remedy's figures count the battery's support too. A 20 times bigger motor
    # fails; on a drive 40 000 kW draws 20 · 2.352941 · 0.312250 = 14.694118 Mvar.
    n.links.loc["mill", "motor_kw"] = 40000.0
    row = _row(d, n)
    by = {o["method"]: o["du_pct"] for o in row["motor_start"]["options"]}
    assert row["verdict"] == "warn" and by["dol"] == pytest.approx(row["project_value"], abs=1e-4)
    assert by["vfd"] == pytest.approx((14.694118 - q) / (sk / 1.1) * 100, abs=1e-4)


def test_without_a_limit_the_row_is_unknown(tmp_path):
    from tests.test_grid_readiness import _profile_without

    name, dirs = _profile_without(tmp_path, "rvc_limit_pct")
    rows = _rows(G.grid_readiness(tmp_path, _site(), name, profile_dirs=dirs))
    row = rows["motor_start:mill"]
    assert row["verdict"] == "unknown" and row["limit"] is None


def test_a_computed_motor_start_row_is_checked_by_its_declared_rule(tmp_path):
    from harness import grid_readiness_calculations as R

    assert R.disposition(_row(tmp_path, _site(method="dol"))) == ("checked", "warn")
    assert R.disposition(_row(tmp_path, _site(method="vfd"))) == ("checked", "pass")
    assert R.disposition(_row(tmp_path, _site(method="")))[0] == "unknown"


def test_a_string_yes_flagged_process_unit_gets_its_motor_start_row(tmp_path):
    """The flag rule is the shared one: "yes" (an object-dtype string) is a process unit."""
    n = _site()
    n.links["eh_process"] = pd.Series([False, "yes"], index=n.links.index, dtype=object)
    row = _row(tmp_path, n)
    assert row["project_value"] == pytest.approx(9.8761, abs=1e-4) and row["verdict"] == "warn"


# ── the remedy of a failed row (integrated design, issue 28) ──────────────────


def test_a_failed_row_names_the_start_method_as_the_remedy_right_after_the_result(tmp_path):
    # The fixture's 2000 kW: DOL 9.876 %, soft starter 4.849 %, drive 0.539 % (hand values in tests/gridspine).
    row = _row(tmp_path, _site(method="dol"))
    assert ("dU 9.876 % (above 3 %). Another start method would meet the limit of 3 %. Estimated voltage change: "
            "variable-speed drive 0.5 % (within the limit), soft starter 4.8 % (above, only for a motor that starts "
            "unloaded through a clutch), direct on line 9.9 % (in use, above). Assumed data behind this result: "
            "start current and power factor, the limit, the fault level. The PoC has no minimum") in row["note"]
    ms = row["motor_start"]
    assert [(o["method"], o["verdict"], o["in_use"]) for o in ms["options"]] == [
        ("dol", "fail", True), ("soft", "fail", False), ("vfd", "pass", False)]
    assert ms["remedy"] in row["note"]
    assert ms["assumed_inputs"] == ["start current and power factor", "the limit", "the fault level"]


def test_applying_the_remedy_to_a_unit_with_its_own_multiple_gives_the_named_value(tmp_path):
    n = _site(method="dol")
    n.links["i_start_pu"] = [math.nan, 7.0]
    row = _row(tmp_path, n)
    assert "also clear or replace the entered start current multiple" in row["note"]
    named = next(o for o in row["motor_start"]["options"] if o["method"] == "vfd")["du_pct"]
    n.links.loc["mill", ["start_method", "i_start_pu"]] = ["vfd", math.nan]
    after = _row(tmp_path, n)
    assert after["verdict"] == "pass" and after["project_value"] == pytest.approx(named, abs=1e-4)
    assert named == pytest.approx(0.538784, rel=1e-5)


def test_a_pass_has_no_remedy_and_stays_marked_assumed(tmp_path):
    row = _row(tmp_path, _site(method="vfd"))
    assert row["verdict"] == "pass" and row["assumed"] is True
    assert row["motor_start"]["options"] == [] and row["motor_start"]["remedy"] is None
    assert "start method would" not in row["note"]


def test_without_a_fault_level_there_is_no_remedy(tmp_path):
    row = _row(tmp_path, _site(sk=math.nan))
    assert row["motor_start"]["remedy"] is None and row["motor_start"]["assumed_inputs"] == []
    assert "within the limit" not in row["note"]


def test_without_a_limit_there_is_no_remedy(tmp_path):
    from tests.test_grid_readiness import _profile_without

    name, dirs = _profile_without(tmp_path, "rvc_limit_pct")
    row = _rows(G.grid_readiness(tmp_path, _site(), name, profile_dirs=dirs))["motor_start:mill"]
    assert row["motor_start"]["remedy"] is None and "within the limit" not in row["note"]
    assert "the limit" not in row["motor_start"]["assumed_inputs"]


def test_a_limit_from_the_grid_code_is_not_listed_as_assumed(tmp_path):
    from tests.test_grid_readiness import _profile_without

    name, dirs = _profile_without(tmp_path)
    path = dirs[0] / f"{name}.yaml"
    code = json.loads(path.read_text())
    code["rvc_limit_pct"].update(value=3.0, clause="Code 4.2", source="code")
    path.write_text(json.dumps(code))
    row = _rows(G.grid_readiness(tmp_path, _site(), name, profile_dirs=dirs))["motor_start:mill"]
    assert row["verdict"] == "warn"
    assert row["motor_start"]["assumed_inputs"] == ["start current and power factor", "the fault level"]
    assert "Assumed data behind this result: start current and power factor, the fault level." in row["note"]
