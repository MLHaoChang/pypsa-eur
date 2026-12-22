"""The motor-start voltage-change screen (grid-to-process issue 18): a fixture PoC at 150 MVA and one process
unit with a 2000 kW motor, every value checked against a hand calculation."""
import math

import pandas as pd
import pytest

from gridspine.schema.contracts import ContractError
from gridspine.static import motor_start as ms

LIMIT = 3.0
POC = {"PoC": ms.Source(sk_mva=150.0)}
# Hand values. S_rated = 2000 kW / 0.85 = 2.352941 MVA; S_sc = 150 / 1.1 = 136.3636 MVA.
# DOL: S_start = 6 * 2.352941 = 14.117647 MVA, sin phi = sqrt(1 - 0.30^2) = 0.953939,
#      Q_start = 13.467372 Mvar, dU = 13.467372 / 136.3636 * 100 = 9.876076 %  (> 3 %: fail).
# VFD: S_start = 2.352941 MVA, sin phi = sqrt(1 - 0.95^2) = 0.312250,
#      Q_start = 0.734706 Mvar, dU = 0.538784 %  (<= 3 %: pass).
DOL_DU = 9.876076
VFD_DU = 0.538784


def _units(*rows):
    cols = ["unit", "poc", "motor_kw", "start_method", "i_start_pu"]
    return pd.DataFrame([dict(zip(cols, r)) for r in rows], columns=cols)


def _one(method, kw=2000.0, k=None, sources=POC, q_gfm=None, limit=LIMIT):
    return ms.motor_start_table(_units(("Mill", "PoC", kw, method, k)), sources,
                                None if q_gfm is None else {"PoC": q_gfm}, limit).iloc[0]


def test_a_dol_start_fails_by_hand():
    row = _one("dol")
    assert row["s_start_mva"] == pytest.approx(14.117647, rel=1e-6)
    assert row["s_sc_mva"] == pytest.approx(136.363636, rel=1e-6)
    assert row["du_pct"] == pytest.approx(DOL_DU, rel=1e-6)
    assert row["verdict"] == "fail" and row["margin_pct"] == pytest.approx(LIMIT - DOL_DU, rel=1e-6)


def test_a_vfd_start_passes_by_hand():
    row = _one("vfd")
    assert row["du_pct"] == pytest.approx(VFD_DU, rel=1e-6)
    assert row["verdict"] == "pass"


def test_a_soft_start_by_hand():
    # S_start = 3 * 2.352941 = 7.058824 MVA, sin phi = sqrt(1 - 0.35^2) = 0.936750, dU = 4.849057 %.
    assert _one("soft")["du_pct"] == pytest.approx(4.849057, rel=1e-6)


def test_the_units_own_start_multiple_overrides_the_method():
    # DOL at 7 x rated: 7 / 6 of the DOL hand value.
    assert _one("dol", k=7.0)["du_pct"] == pytest.approx(DOL_DU * 7 / 6, rel=1e-6)


def test_q_gfm_zero_and_positive_by_hand():
    zero = _one("dol", q_gfm=0.0)
    assert zero["du_pct"] == pytest.approx(DOL_DU, rel=1e-6) and "Q_gfm 0" not in zero["note"]
    # (13.467372 - 5) / 136.3636 * 100 = 6.209406 %.
    five = _one("dol", q_gfm=5.0)
    assert five["q_gfm_mvar"] == 5.0
    assert five["du_pct"] == pytest.approx(6.209406, rel=1e-6)


def test_q_gfm_not_stated_is_zero_and_says_so():
    row = _one("dol")
    assert row["q_gfm_mvar"] == 0.0 and row["du_pct"] == pytest.approx(DOL_DU, rel=1e-6)
    assert "Q_gfm 0 (conservative)" in row["note"]


def test_q_gfm_above_the_start_draw_gives_zero_not_a_rise():
    assert _one("vfd", q_gfm=5.0)["du_pct"] == 0.0


def test_the_minimum_case_is_used_when_the_poc_has_one():
    # S_k''min 150 MVA / c_min 1.0 (above 1 kV): dU = 13.467372 / 150 * 100 = 8.978248 %.
    row = _one("dol", sources={"PoC": ms.Source(sk_mva=400.0, sk_min_mva=150.0, vn_kv=110.0)})
    assert row["sk_case"] == "min" and row["c"] == 1.0 and row["sk_mva"] == 150.0
    assert row["du_pct"] == pytest.approx(8.978248, rel=1e-6)
    assert "minimum case" in row["note"] and "entered" not in row["note"]


def test_an_unknown_voltage_takes_the_smaller_s_sc():
    row = _one("dol", sources={"PoC": ms.Source(sk_min_mva=150.0)})
    assert row["c"] == 1.0


def test_without_a_minimum_case_the_entered_sk_is_used_and_noted():
    row = _one("dol")
    assert row["sk_case"] == "entered" and row["c"] == 1.1
    assert "the PoC has no minimum short-circuit case: the entered S_k'' 150 MVA / c_max 1.1 is used" in row["note"]


@pytest.mark.parametrize("kw, method, missing", [
    (None, None, "Motor rating and Start method"), (2000.0, None, "Start method"), (None, "dol", "Motor rating"),
    (float("nan"), "", "Motor rating and Start method")])
def test_a_unit_without_motor_fields_is_unknown_never_pass(kw, method, missing):
    row = _one(method, kw=kw)
    assert row["verdict"] == "unknown" and row["du_pct"] is None
    assert row["note"] == f"no input: {missing} not set"


def test_no_short_circuit_level_is_unknown():
    row = _one("dol", sources={})
    assert row["verdict"] == "unknown" and row["note"] == ms.NO_SK


def test_no_limit_is_unknown_with_the_value_shown():
    row = _one("dol", limit=None)
    assert row["verdict"] == "unknown" and row["du_pct"] == pytest.approx(DOL_DU, rel=1e-6)


@pytest.mark.parametrize("kw, method, k, match", [
    (-1.0, "dol", None, "Motor rating must be 0 or more"), (2000.0, "star-delta", None, "Start method"),
    (2000.0, "dol", -2.0, "Start current multiple must be above 0"),
    (2000.0, "dol", 0.0, "Start current multiple must be above 0")])
def test_malformed_inputs_are_refused(kw, method, k, match):
    with pytest.raises(ContractError, match=match):
        _one(method, kw=kw, k=k)


def test_duplicate_units_are_refused():
    with pytest.raises(ContractError, match="duplicate"):
        ms.motor_start_table(_units(("M", "PoC", 1.0, "dol", None), ("M", "PoC", 1.0, "dol", None)), POC, None, 3.0)


def test_the_limit_reads_rvc_limit_pct_and_a_demo_value_says_planning_level():
    value, clause = ms.limit_from_profile({"rvc_limit_pct": {"value": 3.0, "clause": "3 % used", "source": "assumed"}})
    assert value == 3.0 and clause == f"3 % used; {ms.PLANNING_LEVEL}"
    assert "planning level, not an emission limit allocated to this installation" in clause
    value, clause = ms.limit_from_profile({"rvc_limit_pct": {"value": 5.0, "clause": "Code 4.2", "source": "code"}})
    assert (value, clause) == (5.0, "Code 4.2")
    assert ms.limit_from_profile({}) == (None, None)


def test_the_start_methods_match_the_gui():
    assert ms.START_METHODS == tuple(ms.START_MULTIPLE) == tuple(ms.START_PF)
    assert math.isclose(ms.START_MULTIPLE["dol"], 6.0)


# ── the remedy of a failed start (integrated design, issue 28) ─────────────────
# The concentrator's mill: 6000 kW on 150 MVA. S_rated = 6 / 0.85 = 7.058824 MVA, S_sc = 136.3636 MVA.
# DOL: 6 * 7.058824 * 0.953939 / 136.3636 = 29.628229 %. Soft: 3 * 7.058824 * 0.936750 / 136.3636 = 14.547172 %.
# VFD: 7.058824 * 0.312250 / 136.3636 = 1.616352 %.
MILL = {"unit": "mill", "motor_kw": 6000.0, "start_method": "dol", "i_start_pu": None}


def _options(unit=None, q_gfm=None, limit=LIMIT, source=POC["PoC"]):
    return ms.start_method_options({**MILL, **(unit or {})}, source, q_gfm, limit)


def test_every_start_methods_dip_by_hand():
    by = {o["method"]: o for o in _options()}
    assert tuple(by) == ms.START_METHODS
    assert by["dol"]["du_pct"] == pytest.approx(29.628229, rel=1e-6)
    assert by["soft"]["du_pct"] == pytest.approx(14.547172, rel=1e-6)
    assert by["vfd"]["du_pct"] == pytest.approx(1.616352, rel=1e-6)
    assert [by[m]["verdict"] for m in ("dol", "soft", "vfd")] == ["fail", "fail", "pass"]
    assert [m for m in by if by[m]["in_use"]] == ["dol"]


def test_the_options_count_the_grid_forming_support():
    # VFD: Q_start 2.204117 Mvar - 1 = 1.204117; / 136.3636 = 0.883019 %.
    by = {o["method"]: o["du_pct"] for o in _options(q_gfm=1.0)}
    assert by["vfd"] == pytest.approx(0.883019, rel=1e-5)


def test_the_remedy_names_each_method_the_fitting_one_first():
    assert ms.remedy_text(_options(), LIMIT) == (
        "Another start method would meet the limit of 3 %. Estimated voltage change: variable-speed drive 1.6 % "
        "(within the limit), soft starter 14.5 % (above, only for a motor that is clutched and started unloaded), "
        "direct on line 29.6 % (in use, above).")


def test_no_method_within_the_limit_says_so():
    text = ms.remedy_text(_options(limit=1.0), 1.0)
    assert text.startswith("No start method meets the limit of 1 %. Estimated voltage change: variable-speed drive 1.6 %")
    assert text.endswith("A smaller motor or a stronger grid connection would lower it.")
    assert "within the limit" not in text and "Another start method" not in text


def test_a_method_without_an_estimate_is_named_and_nothing_is_ruled_out():
    options = _options(limit=1.0)
    options[1].update(du_pct=None, verdict="unknown")
    text = ms.remedy_text(options, 1.0)
    assert "soft starter not estimated" in text
    assert "No start method" not in text and "would lower it" not in text


def test_a_pass_an_unknown_and_a_missing_limit_have_no_remedy():
    assert ms.remedy_text(_options({"start_method": "vfd"}), LIMIT) is None
    assert ms.remedy_text(_options(source=None), LIMIT) is None
    assert ms.remedy_text(_options(limit=None), None) is None
    assert ms.remedy_text(_options(), None) is None, "a failed start with no limit to compare against"
    assert ms.remedy_text([], LIMIT) is None, "a row that did not fail passes no options"


def test_applying_the_remedy_gives_the_value_it_named():
    """The entered multiple applies to any method, so the text says to clear it; then the check gives 1.6 %."""
    own = {"i_start_pu": 7.0}
    options = _options(own)
    # 7 / 6 of 29.628229.
    assert next(o for o in options if o["in_use"])["du_pct"] == pytest.approx(34.566267, rel=1e-6)
    text = ms.remedy_text(options, LIMIT, own_multiple=7.0)
    assert "Direct on line uses the entered 7 × rated current, the others use default values." in text
    assert "also clear or replace the entered start current multiple" in text
    assert _one("vfd", kw=6000.0, k=None)["du_pct"] == pytest.approx(1.616352, rel=1e-6)
    # Kept, it calculates the drive at 7 x rated and fails: 7 * 1.616352.
    kept = _one("vfd", kw=6000.0, k=7.0)
    assert kept["du_pct"] == pytest.approx(11.314467, rel=1e-6) and kept["verdict"] == "fail"
    assert "entered" not in ms.remedy_text(_options(), LIMIT)


@pytest.mark.parametrize("value, shown", [(14.547, "14.5 %"), (3.04, "3.04 %"), (2.96, "3.0 %"), (3.0004, "3.0004 %")])
def test_rounding_never_hides_the_side_of_the_limit(value, shown):
    assert ms.percent_text(value, 3.0) == shown


def test_the_assumed_inputs_name_only_what_applies():
    assert ms.assumed_inputs(None, True, True) == ["start current and power factor", "the limit", "the fault level"]
    assert ms.assumed_inputs(7.0, False, True) == ["start power factor", "the fault level"]
    assert ms.assumed_inputs(None, True, False) == ["start current and power factor", "the limit"]


@pytest.mark.parametrize("own", [6.0, 2.0])
def test_a_drive_that_fails_only_on_its_entered_multiple_is_not_called_hopeless(own):
    """A user who changed the method and left the old multiple: by default the drive gives 1.616352 %."""
    options = _options({"start_method": "vfd", "i_start_pu": own})
    used = next(o for o in options if o["in_use"])
    assert used["verdict"] == "fail" and used["default_verdict"] == "pass"
    assert used["default_du_pct"] == pytest.approx(1.616352, abs=1e-6)
    text = ms.remedy_text(options, LIMIT, own_multiple=own)
    assert text.startswith(
        "With the default start current, a variable-speed drive would give 1.6 %, within the limit of 3 %. Check that "
        "the entered start current multiple belongs to this start method. Estimated voltage change: "
    )
    assert "No start method" not in text and "smaller motor" not in text


def test_a_drive_that_fails_with_and_without_its_entered_multiple_has_no_fitting_method():
    options = _options({"start_method": "vfd", "i_start_pu": 6.0}, limit=1.0)
    text = ms.remedy_text(options, 1.0, own_multiple=6.0)
    assert text.startswith("No start method meets the limit of 1 %.") and "With the default" not in text
    assert "A smaller motor or a stronger grid connection would lower it." in text


def test_direct_on_line_that_fits_by_default_is_named_without_an_article():
    options = _options({"motor_kw": 300.0, "i_start_pu": 20.0})
    text = ms.remedy_text(options, LIMIT, own_multiple=20.0)
    assert "With the default start current, direct on line would give 1.5 %, within the limit of 3 %." in text


def test_only_the_method_in_use_with_its_own_multiple_carries_a_default_value():
    assert not any("default_verdict" in o for o in _options())
    by = {o["method"]: "default_verdict" in o for o in _options({"i_start_pu": 7.0})}
    assert by == {"dol": True, "soft": False, "vfd": False}
