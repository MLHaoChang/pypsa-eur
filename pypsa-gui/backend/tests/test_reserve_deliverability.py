"""Operating-reserve products and their deliverability (DC study chain 23).

Spinning (10 min response) is the operating reserve's own row; fast (10 s) is an opt-in second row on a share of
the same requirement. A unit's reserve is capped by its ramp over the product's response time, per snapshot;
a battery's by η_d·SOC over the product's duration. GK A (52) conditions R1–R8 (issue 23 Comments).
"""

from __future__ import annotations

import hashlib
import json
import queue

import numpy as np
import pandas as pd
import pypsa
import pytest
from pydantic import ValidationError

from models.schemas import SolverConfigSchema
from services.reliability_goal import goal_free_config, invalid_goal_fields
from services.solver import scuc
from services.solver.operating_reserve import (
    ROW_FAST,
    _product_block,
    _wrap_with_operating_reserve,
    add_rows,
    operating_reserve_result,
    products_of,
    shares_of,
)
from services.solver_service import SolverConfig, build_lp_chain

from tests.test_homer_operating_reserve import _mixed_fleet, _terms

FIELDS = (
    "reserve_fast_share",
    "reserve_fast_response_s",
    "reserve_fast_duration_min",
    "reserve_spinning_response_min",
    "reserve_spinning_duration_min",
)

# Recorded on master (f414197c) by `_master_fixture` below: the LP file's sha256 and the solved objective.
MASTER_LP_SHA = "28140de6df91f7eea1ac63c5620f927b891a5f3187e1800749c213f04253691a"
MASTER_OBJECTIVE = 20000.0
MASTER_CONSTRAINTS = [
    "Bus-nodal_balance",
    "Generator-com-ext-p-lower",
    "Generator-com-ext-p-lower-nonneg",
    "Generator-com-ext-p-upper-bigM",
    "Generator-com-ext-p-upper-cap",
    "Generator-com-p-lower",
    "Generator-com-p-upper",
    "Generator-com-status-min_up_time_must_stay_up",
    "Generator-com-transition-shut-down",
    "Generator-com-transition-start-up",
    "Generator-ext-p-lower",
    "Generator-ext-p-upper",
    "Generator-ext-p_nom-lower",
    "Generator-ext-p_nom-upper",
    "Generator-fix-p-lower",
    "Generator-fix-p-upper",
    "Generator-shut_down-p-fixed-upper",
    "Generator-start_up-p-fixed-upper",
    "Generator-status-p-fixed-upper",
    "operating_reserve",
    "operating_reserve-Generator-h-capacity",
    "operating_reserve-Generator-h-status",
]
MASTER_SHARES = dict(
    reserve_share_load=0.3, reserve_share_pv=0.1, reserve_share_wind=0.2
)
# sha256 of goal_free_config(SolverConfig()) on master (test_homer_renewable_fraction pins the same literal).
MASTER_DEFAULT_CONFIG_SHA = (
    "9b89ba730791f6d73b395db5f74240d82204cc3c58ba5109b8212cd5385fb281"
)
MASTER_RESULT_KEYS = {"shares", "not_counted", "per_snapshot", "binding", "reason"}
MASTER_ROW_KEYS = {"snapshot", "required_mw", "held_mw", "binding"}


def _cfg_sha(cfg) -> str:
    return hashlib.sha256(
        json.dumps(goal_free_config(cfg), sort_keys=True, default=str).encode()
    ).hexdigest()


def _master_fixture() -> pypsa.Network:
    n = _mixed_fleet()
    n.remove("StorageUnit", ["bess", "flex"])
    return n


def _fn(n, cfg, q=None):
    return _wrap_with_operating_reserve(n, None, SolverConfig(**cfg), q)


def _optimize(n, cfg):
    status, _ = n.optimize(solver_name="highs", extra_functionality=_fn(n, cfg))
    assert status == "ok"
    return n


# ── R4: off and unramped is master's LP, byte for byte ──────────────────────


def test_default_products_leave_the_lp_byte_identical_to_master(tmp_path):
    n = _master_fixture()
    n.optimize.create_model()
    _fn(n, MASTER_SHARES)(n, n.snapshots)
    assert sorted(n.model.constraints) == MASTER_CONSTRAINTS
    p = tmp_path / "m.lp"
    n.model.to_file(p, io_api="lp")
    assert hashlib.sha256(p.read_bytes()).hexdigest() == MASTER_LP_SHA
    assert _optimize(_master_fixture(), MASTER_SHARES).objective == pytest.approx(
        MASTER_OBJECTIVE, abs=1e-6
    )


def test_a_nan_ramp_keeps_todays_form_byte_for_byte(tmp_path):
    n = _master_fixture()
    n.generators["ramp_limit_up"] = np.nan
    n.optimize.create_model()
    _fn(n, MASTER_SHARES)(n, n.snapshots)
    p = tmp_path / "m.lp"
    n.model.to_file(p, io_api="lp")
    assert hashlib.sha256(p.read_bytes()).hexdigest() == MASTER_LP_SHA


def test_an_infinite_ramp_keeps_todays_reserve_rows():
    # PyPSA writes its own (non-binding) ramp rows for an infinite limit; the reserve's rows stay master's.
    n = _master_fixture()
    n.generators["ramp_limit_up"] = np.inf
    n.optimize.create_model()
    _fn(n, MASTER_SHARES)(n, n.snapshots)
    ours = sorted(k for k in n.model.constraints if k.startswith("operating_reserve"))
    assert ours == [k for k in MASTER_CONSTRAINTS if k.startswith("operating_reserve")]
    assert sorted(
        k for k in n.model.variables if k.startswith("operating_reserve")
    ) == ["operating_reserve-Generator-h"]


# ── R1 / R7: ramp × response time, per snapshot ─────────────────────────────

# Non-uniform steps: 30, 60 and 60 minutes.
STEPS_H = (0.5, 1.0, 1.0)
P_NOM, RAMP, LOAD = 8.0, 0.3, 2.0


def _ramped(kind: str, ramp=RAMP, steps_h=STEPS_H) -> pypsa.Network:
    """A cheap unit ``g`` of ``kind`` with a ramp limit serves a 2 MW load; ``dear`` (extendable, no ramp limit)
    is bought for whatever reserve ``g`` cannot deliver, so its size reads the shortfall."""
    n = pypsa.Network()
    start = pd.Timestamp("2030-01-01")
    times = [start]
    for h in steps_h[:-1]:
        times.append(times[-1] + pd.Timedelta(hours=h))
    n.set_snapshots(pd.DatetimeIndex(times))
    n.snapshot_weightings.loc[:, :] = np.array(steps_h)[:, None]
    n.add("Carrier", "gas")
    n.add("Bus", "ac", carrier="AC")
    n.add("Load", "site", bus="ac", p_set=LOAD)
    kw = dict(bus="ac", carrier="gas", marginal_cost=10.0, ramp_limit_up=ramp)
    if kind == "fixed":
        kw.update(p_nom=P_NOM)
    elif kind == "committable":
        kw.update(p_nom=P_NOM, committable=True)
    elif kind == "extendable":
        kw.update(p_nom_extendable=True, p_nom_max=P_NOM, capital_cost=0.1)
    elif kind == "both":
        kw.update(
            p_nom=P_NOM,
            p_nom_extendable=True,
            p_nom_max=P_NOM,
            committable=True,
            capital_cost=0.1,
        )
    n.add("Generator", "g", **kw)
    n.add(
        "Generator",
        "dear",
        bus="ac",
        carrier="gas",
        p_nom_extendable=True,
        capital_cost=1_000.0,
        marginal_cost=1_000.0,
    )
    return n


KINDS = ["fixed", "committable", "extendable", "both"]


@pytest.mark.parametrize("kind", KINDS)
def test_a_units_spinning_reserve_is_at_most_its_ramp_over_the_response_time(kind):
    # T = 15 min: g delivers 8·0.3·15/30 = 1.2 MW in the 30-minute step and 8·0.3·15/60 = 0.6 in the hour steps.
    n = _optimize(
        _ramped(kind),
        {"reserve_share_load": 1.0, "reserve_spinning_response_min": 15.0},
    )
    assert n.generators.p_nom_opt["dear"] == pytest.approx(LOAD - 0.6, abs=1e-6)
    out = operating_reserve_result(
        n,
        shares_of({"reserve_share_load": 1.0}),
        {"reserve_spinning_response_min": 15.0},
    )
    held_g = [
        next(h["held_mw"] for h in row["holders"] if h["name"] == "g")
        for row in out["per_snapshot"]
        if row["binding"]
    ]
    assert held_g and max(held_g) <= 1.2 + 1e-6
    assert held_g[-1] == pytest.approx(0.6, abs=1e-6)


@pytest.mark.parametrize("kind", KINDS)
def test_a_units_fast_reserve_is_at_most_its_ramp_over_ten_seconds(kind):
    # Fast at T = 12 s: 8·0.3·(12/60)/60 = 0.008 MW in the hour steps, so dear holds the rest of the fast need.
    cfg = {
        "reserve_share_load": 1.0,
        "reserve_fast_share": 1.0,
        "reserve_fast_response_s": 12.0,
    }
    n = _optimize(_ramped(kind), cfg)
    assert n.generators.p_nom_opt["dear"] == pytest.approx(LOAD - 0.008, abs=1e-6)


def test_a_zero_ramp_limit_holds_no_reserve():
    n = _optimize(_ramped("fixed", ramp=0.0), {"reserve_share_load": 1.0})
    assert n.generators.p_nom_opt["dear"] == pytest.approx(LOAD, abs=1e-6)


@pytest.mark.parametrize("ramp", [np.nan, np.inf])
def test_an_unlimited_ramp_holds_its_whole_headroom(ramp):
    n = _optimize(
        _ramped("fixed", ramp=ramp),
        {"reserve_share_load": 1.0, "reserve_fast_share": 1.0},
    )
    assert n.generators.p_nom_opt["dear"] == pytest.approx(0.0, abs=1e-6)


def test_a_zero_weight_snapshot_bounds_nothing_by_ramp():
    n = _ramped("fixed", steps_h=(1.0, 1.0, 1.0))
    n.snapshot_weightings.loc[n.snapshots[0], "generators"] = 0.0
    n = _optimize(n, {"reserve_share_load": 1.0})
    # The hour steps still cap g at 8·0.3·10/60 = 0.4.
    assert n.generators.p_nom_opt["dear"] == pytest.approx(LOAD - 0.4, abs=1e-6)


# ── R2 / R7: a battery holds at most η_d·SOC over the product's duration ───

SOC0, ETA_D = 2.0, 0.8


def _battery(role: str | None = None) -> pypsa.Network:
    """30-minute steps; g serves the 5 MW load at its full size (no headroom); a battery with SOC 2 MWh that can
    neither charge nor (at 1e6 per MWh) discharge to free g's headroom; dear is bought for the shortfall."""
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=3, freq="30min"))
    n.snapshot_weightings.loc[:, :] = 0.5
    n.add("Carrier", "gas")
    n.add("Carrier", "battery")
    n.add("Bus", "ac", carrier="AC")
    n.add("Load", "site", bus="ac", p_set=5.0)
    n.add("Generator", "g", bus="ac", carrier="gas", p_nom=5.0, marginal_cost=10.0)
    n.add(
        "Generator",
        "dear",
        bus="ac",
        carrier="gas",
        p_nom_extendable=True,
        capital_cost=1_000.0,
        marginal_cost=1_000.0,
    )
    n.add(
        "StorageUnit",
        "bess",
        bus="ac",
        carrier="battery",
        p_nom=20.0,
        max_hours=1.0,
        p_min_pu=0.0,
        efficiency_dispatch=ETA_D,
        efficiency_store=0.9,
        marginal_cost=1e6,
        cyclic_state_of_charge=False,
        state_of_charge_initial=SOC0,
    )
    if role is not None:
        n.storage_units["eh_bess_role"] = role
    return n


def test_a_battery_at_low_soc_holds_no_more_spinning_than_soc_over_duration():
    # D = 90 min: η_d·soc/D = 0.8·2/1.5 MW, below the step-energy bound 0.8·2/0.5 = 3.2 and the 20 MW PCS.
    cfg = {"reserve_share_load": 1.0, "reserve_spinning_duration_min": 90.0}
    n = _optimize(_battery(), cfg)
    assert n.generators.p_nom_opt["dear"] == pytest.approx(
        5.0 - ETA_D * SOC0 / 1.5, abs=1e-6
    )
    out = operating_reserve_result(n, shares_of(cfg), cfg)
    for row in out["per_snapshot"]:
        bess = [h for h in row.get("holders", []) if h["name"] == "bess"]
        assert not bess or bess[0]["held_mw"] <= ETA_D * SOC0 / 1.5 + 1e-6


def test_the_default_spinning_duration_is_an_hour():
    n = _optimize(_battery(), {"reserve_share_load": 1.0})
    assert n.generators.p_nom_opt["dear"] == pytest.approx(5.0 - ETA_D * SOC0, abs=1e-6)


def test_a_battery_at_low_soc_holds_no_more_fast_than_soc_over_duration():
    # Fast D = 96 min: 0.8·2/1.6 = 1.0 MW; spinning (60 min) allows 1.6, so the fast row sizes dear at 4.
    cfg = {
        "reserve_share_load": 1.0,
        "reserve_fast_share": 1.0,
        "reserve_fast_duration_min": 96.0,
    }
    n = _optimize(_battery(), cfg)
    assert n.generators.p_nom_opt["dear"] == pytest.approx(
        5.0 - ETA_D * SOC0 / 1.6, abs=1e-6
    )


def test_a_load_side_battery_holds_nothing_in_either_product():
    cfg = {"reserve_share_load": 1.0, "reserve_fast_share": 0.5}
    n = _optimize(_battery("load_side"), cfg)
    assert n.generators.p_nom_opt["dear"] == pytest.approx(5.0, abs=1e-6)


@pytest.mark.parametrize("role", ["generation_side", "both"])
def test_a_reserve_role_battery_holds_in_both_products(role):
    cfg = {"reserve_share_load": 1.0, "reserve_fast_share": 1.0}
    n = _optimize(_battery(role), cfg)
    # Fast D = 10 min: 0.8·2/(1/6) = 9.6, capped at the step energy 3.2; spinning: 1.6.
    assert n.generators.p_nom_opt["dear"] == pytest.approx(5.0 - 1.6, abs=1e-6)


# ── R3: fast ⊂ spinning; with SCUC, one MW never covers both N-1 and fast ───


def _scuc_fleet() -> pypsa.Network:
    """g1 (lost) serves a 10 MW load; ``slow`` (10 MW, ramp 6 p.u. per hour step: all 10 MW within 10 min, 1/6 MW
    within 10 s); ``fast`` extendable without a ramp limit."""
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=2, freq="h"))
    n.add("Carrier", "gas")
    n.add("Bus", "ac", carrier="AC")
    n.add("Load", "site", bus="ac", p_set=10.0)
    d = dict(bus="ac", carrier="gas")
    n.add("Generator", "g1", p_nom=10.0, marginal_cost=1.0, **d)
    n.add("Generator", "slow", p_nom=10.0, marginal_cost=50.0, ramp_limit_up=6.0, **d)
    n.add(
        "Generator",
        "fast",
        p_nom_extendable=True,
        capital_cost=1_000.0,
        marginal_cost=2_000.0,
        **d,
    )
    return n


def test_fast_nests_in_spinning_so_n1_never_shares_its_mw():
    # R = 0.2·10 = 2 MW and the fast need = 1.0·R = 2 MW. N-1 of g1: slow 10 + fast ≥ 10 + 2, so fast = 2.
    # Were slow's or fast's MW allowed to cover both the loss and the fast need, the fast row alone would size
    # fast at 2 − 1/6 = 1.833 (and N-1 without R at 0).
    cfg = SolverConfig(
        reserve_share_load=0.2,
        reserve_fast_share=1.0,
        scuc=True,
        scuc_contingencies=["g1"],
    )
    n = _scuc_fleet()
    status, _ = n.optimize(
        solver_name="highs",
        extra_functionality=build_lp_chain(n, cfg, queue.SimpleQueue()),
    )
    assert status == "ok"
    assert n.generators.p_nom_opt["fast"] == pytest.approx(2.0, abs=1e-6)


# ── R2 / Q3: SCUC's battery responder takes the same η_d·soc/D_spin bound ──


def test_scuc_battery_response_is_at_most_soc_over_the_spinning_duration():
    n = _battery()
    cfg = SolverConfig(
        scuc=True, scuc_contingencies=["g"], reserve_spinning_duration_min=90.0
    )
    status, _ = n.optimize(
        solver_name="highs",
        extra_functionality=build_lp_chain(n, cfg, queue.SimpleQueue()),
    )
    assert status == "ok"
    # Losing g (5 MW): bess responds at most 0.8·2/1.5; dear covers the rest.
    assert n.generators.p_nom_opt["dear"] == pytest.approx(
        5.0 - ETA_D * SOC0 / 1.5, abs=1e-6
    )


# ── R5: fingerprint and investment-case digest ─────────────────────────────


@pytest.mark.parametrize("key", FIELDS)
def test_defaults_keep_masters_config_digest(key):
    assert _cfg_sha(SolverConfig(**{key: None})) == MASTER_DEFAULT_CONFIG_SHA
    assert key not in goal_free_config(SolverConfig())


@pytest.mark.parametrize(
    "key, v",
    [
        ("reserve_fast_share", 0.3),
        ("reserve_fast_response_s", 5.0),
        ("reserve_fast_duration_min", 15.0),
        ("reserve_spinning_response_min", 5.0),
        ("reserve_spinning_duration_min", 30.0),
    ],
)
def test_a_set_product_moves_the_config_digest(key, v):
    assert _cfg_sha(SolverConfig(**{key: v})) != MASTER_DEFAULT_CONFIG_SHA
    assert goal_free_config(SolverConfig(**{key: v}))[key] == v


def test_the_investment_case_digest_reads_the_products():
    from dataclasses import asdict

    from services.finance.investment_case_runner import assumptions_digest

    def part(cfg):
        kw = dict(finance=None, commercial=None, dispatch=None, packs={})
        return assumptions_digest(**kw, solver=asdict(cfg))[1]["solver_config"]

    base = part(SolverConfig())
    for key in FIELDS:
        assert part(SolverConfig(**{key: None})) == base
    assert part(SolverConfig(reserve_fast_share=0.4)) != base


@pytest.mark.parametrize(
    "key, bad",
    [
        ("reserve_fast_share", 1.5),
        ("reserve_fast_share", -0.1),
        ("reserve_fast_response_s", 0.0),
        ("reserve_fast_duration_min", -1.0),
        ("reserve_spinning_response_min", float("inf")),
        ("reserve_spinning_duration_min", float("nan")),
    ],
)
def test_a_bad_product_setting_is_refused(key, bad):
    with pytest.raises(ValidationError):
        SolverConfigSchema(**{key: bad})
    assert key in invalid_goal_fields({key: bad})


# ── R6: the result payload ──────────────────────────────────────────────────


def test_with_fast_off_the_result_is_masters_shape():
    n = _optimize(_master_fixture(), MASTER_SHARES)
    out = operating_reserve_result(n, shares_of(MASTER_SHARES))
    assert set(out) == MASTER_RESULT_KEYS
    assert all(MASTER_ROW_KEYS <= set(r) for r in out["per_snapshot"])
    assert all(set(r) - MASTER_ROW_KEYS <= {"holders"} for r in out["per_snapshot"])


def test_with_fast_on_the_result_adds_a_product_block_with_assumed_defaults():
    cfg = {**MASTER_SHARES, "reserve_fast_share": 0.5}
    n = _optimize(_master_fixture(), cfg)
    out = operating_reserve_result(n, shares_of(cfg), cfg)
    assert set(out) == MASTER_RESULT_KEYS | {"products"}
    spin, fast = out["products"]
    assert (spin["key"], fast["key"]) == ("spinning", "fast")
    assert spin["response_s"] == 600.0 and spin["duration_min"] == 60.0
    assert fast["response_s"] == 10.0 and fast["duration_min"] == 10.0
    assert spin["assumed"] == ["response_s", "duration_min"] == fast["assumed"]
    assert fast["share"] == 0.5
    for f_row, s_row in zip(fast["per_snapshot"], out["per_snapshot"]):
        assert f_row["required_mw"] == pytest.approx(0.5 * s_row["required_mw"])
        assert f_row["held_mw"] >= f_row["required_mw"] - 1e-6


def test_products_of_reads_overrides_and_marks_only_defaults_assumed():
    spin, fast = products_of(
        {"reserve_fast_share": 0.2, "reserve_spinning_duration_min": 30.0}
    )
    assert spin.duration_h == 0.5 and "duration_min" not in spin.assumed
    assert fast.response_min == pytest.approx(10 / 60)
    assert products_of({}) and len(products_of({})) == 1


# ── R2 amended: a cancelled charge is credited for at most the step ────────


def _charging_quarter_hours() -> pypsa.Network:
    """15-minute steps; a 20 MW battery (η_d 0.8, η_s 0.9) charging at 4 MW with soc(t) = 3 MWh."""
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=2, freq="15min"))
    n.snapshot_weightings.loc[:, :] = 0.25
    n.add("Carrier", "battery")
    n.add("Bus", "ac", carrier="AC")
    n.add("Load", "site", bus="ac", p_set=5.0)
    n.add("Generator", "g", bus="ac", p_nom=10.0, marginal_cost=1.0)
    n.add(
        "StorageUnit",
        "bess",
        bus="ac",
        carrier="battery",
        p_nom=20.0,
        max_hours=1.0,
        efficiency_dispatch=ETA_D,
        efficiency_store=0.9,
    )
    return n


def test_a_charging_battery_is_credited_its_cancelled_charge_for_at_most_the_step():
    # D = 1 h, w = 0.25 h: (0.8·3 + min(1, 0.25)·4)/1 = 3.4 MW. Crediting the charge for all of D would give
    # (0.8·3 + 4)/1 = 6.4; the step-energy bound is 4 + 0.8·(3/0.25 − 0.9·4) = 10.72, the PCS 24.
    n = _charging_quarter_hours()
    sns = n.snapshots
    n.generators.loc["g", "p_nom"] = (
        9.0  # g at its cap: no headroom, so the row binds and names its holders
    )
    n.generators_t.p = pd.DataFrame({"g": 9.0}, index=sns)
    n.loads_t.p = pd.DataFrame({"site": 5.0}, index=sns)
    n.storage_units_t.p_dispatch = pd.DataFrame({"bess": 0.0}, index=sns)
    n.storage_units_t.p_store = pd.DataFrame({"bess": 4.0}, index=sns)
    n.storage_units_t.state_of_charge = pd.DataFrame({"bess": 3.0}, index=sns)
    out = operating_reserve_result(n, (1.0, 0.0, 0.0))
    bess = [h for h in out["per_snapshot"][0]["holders"] if h["name"] == "bess"]
    assert bess[0]["held_mw"] == pytest.approx(3.4, abs=1e-9)


def test_the_sustain_row_credits_the_charge_for_min_of_duration_and_step():
    from tests.test_homer_operating_reserve import _terms

    n = _charging_quarter_hours()
    n.optimize.create_model()
    _fn(n, {"reserve_share_load": 1.0, "reserve_spinning_duration_min": 40.0})(
        n, n.snapshots
    )
    terms, rhs, sign = _terms(
        n.model, "operating_reserve-StorageUnit-r-duration", n.snapshots[0], "bess"
    )
    assert terms == pytest.approx(
        {
            ("operating_reserve-StorageUnit-r", "bess"): 40 / 60,
            ("StorageUnit-p_store", "bess"): -0.25,
            ("StorageUnit-state_of_charge", "bess"): -ETA_D,
        }
    )
    assert (rhs, sign) == (0.0, "<=")


# ── review follow-ups: hourly batteries stay master's; linked days; fast + N-1 on a battery ─────────────────

# Master's LP digests for the hourly battery fixture, alone and under SCUC: recorded on master f414197c and the
# same on 6feb7739; master last changed operating_reserve.py / scuc.py in 1f97d639, which gives them too. The one under
# SCUC was recorded again for E1-52, which writes what the fleet can still add as a variable of its own; every other
# constraint kept its name.
MASTER_BATTERY_LP_SHA = (
    "df55bd7cbf8e3c18192cc7d4d8e60caf9450d2ea35e8a4ad309daf6b24d12af2"
)
MASTER_BATTERY_OBJECTIVE = 37750.0
MASTER_SCUC_BATTERY_LP_SHA = (
    "faf42564a647c243be6d0a0559a635c9d7336e707d1eb1ecbae5d6a9eefa794d"
)


def _lp_sha(n, tmp_path) -> str:
    p = tmp_path / "m.lp"
    n.model.to_file(p, io_api="lp")
    return hashlib.sha256(p.read_bytes()).hexdigest()


def test_an_hourly_battery_lp_is_masters_byte_for_byte(tmp_path):
    # Every step lasts the spinning duration (60 min), so the sustain row is implied and not added (R4).
    from tests.test_homer_operating_reserve import _network

    cfg = {"reserve_share_load": 0.2}
    n = _network(committable=False, battery=True)
    n.optimize.create_model()
    _fn(n, cfg)(n, n.snapshots)
    assert _lp_sha(n, tmp_path) == MASTER_BATTERY_LP_SHA
    n = _optimize(_network(committable=False, battery=True), cfg)
    assert n.objective == pytest.approx(MASTER_BATTERY_OBJECTIVE, abs=1e-6)


def test_an_hourly_scuc_battery_lp_is_masters_byte_for_byte(tmp_path):
    from tests.test_homer_operating_reserve import _network

    n = _network(committable=False, battery=True)
    n.optimize.create_model()
    scuc._wrap_with_scuc(
        n, None, SolverConfig(scuc=True, scuc_contingencies=["diesel"]), None
    )(n, n.snapshots)
    ours = {c for c in n.model.constraints if c.startswith(("SCUC", scuc.ROW))}
    assert ours == {
        "SCUC-response-generator-fixed",
        "SCUC-response-storage-power-fixed",
        "SCUC-response-storage-energy",
        "SCUC-response-storage-energy-cancel",
        "SCUC-spare",
        f"{scuc.ROW}-0",
    }
    assert _lp_sha(n, tmp_path) == MASTER_SCUC_BATTERY_LP_SHA


def test_the_ramp_cap_reads_the_step_length_not_a_linked_days_weight():
    # Linked representative days scale the generator and objective weightings by the days a day stands for (here
    # 30) and keep the stores weighting at the step length: the cap is still 8·0.3·10/60 = 0.4 per hour step.
    n = _ramped("fixed", steps_h=(1.0, 1.0, 1.0))
    n.snapshot_weightings.loc[:, ["objective", "generators"]] = 30.0
    n = _optimize(n, {"reserve_share_load": 1.0})
    assert n.generators.p_nom_opt["dear"] == pytest.approx(LOAD - 0.4, abs=1e-6)


def _battery_n1() -> pypsa.Network:
    """15-minute steps. g1 (lost) serves the 10 MW load; a 60 MW battery (η_d 0.9) holds 10 MWh and neither charges nor
    (at 1e6 per MWh) discharges; ``slow`` is extendable with ramp 1.5 p.u. per step: all of it within 10 min
    (1.5·10/15 = 1), a sixtieth within 10 s."""
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=2, freq="15min"))
    n.snapshot_weightings.loc[:, :] = 0.25
    n.add("Carrier", "gas")
    n.add("Carrier", "battery")
    n.add("Bus", "ac", carrier="AC")
    n.add("Load", "site", bus="ac", p_set=10.0)
    # g1 runs flat out (p_min_pu 1): it holds no headroom of its own and its loss stays 10 MW.
    n.add(
        "Generator",
        "g1",
        bus="ac",
        carrier="gas",
        p_nom=10.0,
        p_min_pu=1.0,
        marginal_cost=1.0,
    )
    n.add(
        "Generator",
        "slow",
        bus="ac",
        carrier="gas",
        p_nom_extendable=True,
        capital_cost=1_000.0,
        marginal_cost=2_000.0,
        ramp_limit_up=1.5,
    )
    n.add(
        "StorageUnit",
        "bess",
        bus="ac",
        carrier="battery",
        p_nom=60.0,
        max_hours=1.0,
        p_min_pu=0.0,
        efficiency_dispatch=0.9,
        marginal_cost=1e6,
        cyclic_state_of_charge=False,
        state_of_charge_initial=10.0,
    )
    return n


def test_a_batterys_fast_mw_never_also_cover_the_loss():
    # R = 1.0·10 and all of it fast. N-1 of g1: bess (≤ 0.9·10/1 h = 9) + slow ≥ 10 + 10, so slow ≥ 11.
    # Fast: bess's fast MW stay within its 9 MW response, so 9 + slow/60 ≥ 10 and slow = 60. Were the battery's
    # 10-minute fast holding (up to 0.9·10/0.25 = 36) free of its response, slow would be 11.
    cfg = SolverConfig(
        reserve_share_load=1.0,
        reserve_fast_share=1.0,
        scuc=True,
        scuc_contingencies=["g1"],
    )
    n = _battery_n1()
    status, _ = n.optimize(
        solver_name="highs",
        extra_functionality=build_lp_chain(n, cfg, queue.SimpleQueue()),
    )
    assert status == "ok"
    assert n.generators.p_nom_opt["slow"] == pytest.approx(60.0, abs=1e-6)


def test_a_batterys_fast_mw_lie_within_its_spinning_mw_without_scuc():
    # R = 10, all of it fast, no SCUC. Spinning: bess ≤ 0.9·10/1 h = 9, so slow ≥ 1. Fast ⊂ spinning on the one
    # SoC: bess's fast MW ≤ its 9 spinning MW, so 9 + slow/60 ≥ 10 and slow = 60, as with SCUC above. Were the
    # two sustain rows each to count the whole SoC, its fast holding could reach 0.9·10/0.25 = 36 and slow = 1.
    cfg = {"reserve_share_load": 1.0, "reserve_fast_share": 1.0}
    n = _optimize(_battery_n1(), cfg)
    assert n.generators.p_nom_opt["slow"] == pytest.approx(60.0, abs=1e-6)


# ── mutation follow-ups: settings parsing, rows and the product block's slack rule ─────────────


def test_a_boolean_fast_share_is_not_a_share():
    assert [pr.key for pr in products_of({"reserve_fast_share": True})] == ["spinning"]


def test_a_fast_share_above_one_adds_no_fast_product():
    assert [pr.key for pr in products_of({"reserve_fast_share": 1.5})] == ["spinning"]


@pytest.mark.parametrize("bad", [float("inf"), 0.0])
def test_a_non_positive_or_infinite_response_or_duration_falls_back_to_the_default(bad):
    spin, fast = products_of(
        {
            "reserve_fast_share": 0.5,
            "reserve_spinning_response_min": bad,
            "reserve_spinning_duration_min": bad,
            "reserve_fast_response_s": bad,
            "reserve_fast_duration_min": bad,
        }
    )
    assert (spin.response_min, spin.duration_h) == (10.0, 1.0)
    assert fast.response_min == pytest.approx(10 / 60)
    assert fast.duration_h == pytest.approx(10 / 60)
    assert spin.assumed == fast.assumed == ("response_s", "duration_min")


def test_add_rows_without_products_builds_the_spinning_row():
    n = _master_fixture()
    n.optimize.create_model()
    add_rows(n, n.snapshots, (0.3, 0.1, 0.2))
    assert "operating_reserve" in n.model.constraints
    assert ROW_FAST not in n.model.constraints


def test_the_fast_row_takes_its_share_of_the_pv_term_and_of_the_load_term():
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=2, freq="h"))
    for c in ("solar", "diesel"):
        n.add("Carrier", c)
    n.add("Bus", "ac", carrier="AC")
    n.add("Load", "site", bus="ac", p_set=10.0)
    n.add("Generator", "pv", bus="ac", carrier="solar", p_nom=30.0, p_max_pu=0.5)
    n.add(
        "Generator",
        "ext",
        bus="ac",
        carrier="diesel",
        p_nom_extendable=True,
        capital_cost=1_000.0,
        marginal_cost=250.0,
    )
    n.optimize.create_model()
    cfg = {
        "reserve_share_load": 0.2,
        "reserve_share_pv": 0.3,
        "reserve_fast_share": 0.5,
    }
    _fn(n, cfg)(n, n.snapshots)
    t = n.snapshots[0]
    terms, rhs, sign = _terms(n.model, ROW_FAST, t)
    assert sign == ">=" and rhs == pytest.approx(0.5 * 0.2 * 10.0)
    assert terms == pytest.approx(
        {
            ("Generator-p", "pv"): -0.5 * 0.3,
            ("Generator-p", "ext"): -1.0,
            ("Generator-p_nom", "ext"): 1.0,
        }
    )


def test_a_committable_extendable_ramped_unit_is_capped_by_its_solved_size():
    # p_nom 1 is only the starting size; g is built to p_nom_max 8, so it ramps 8·0.3·10/60 = 0.4 per hour step.
    n = _ramped("both", steps_h=(1.0, 1.0, 1.0))
    n.generators.loc["g", "p_nom"] = 1.0
    n = _optimize(n, {"reserve_share_load": 1.0})
    assert n.generators.p_nom_opt["g"] == pytest.approx(P_NOM, abs=1e-6)
    assert n.generators.p_nom_opt["dear"] == pytest.approx(LOAD - 0.4, abs=1e-6)


def test_an_offline_committable_ramped_unit_holds_nothing_in_either_product():
    # Every cap of a committable ramped unit is scaled by its status, so status 0 holds 0 in both products.
    n = _ramped("committable", steps_h=(1.0, 1.0, 1.0))
    n.optimize.create_model()
    _fn(n, {"reserve_share_load": 1.0, "reserve_fast_share": 1.0})(n, n.snapshots)
    t = n.snapshots[1]
    for tag, response_min in (("", 10.0), ("-fast", 10.0 / 60)):
        h = (f"operating_reserve{tag}-Generator-ramped", "g")
        terms, rhs, sign = _terms(
            n.model, f"operating_reserve{tag}-Generator-ramped-status", t, "g"
        )
        assert (rhs, sign) == (0.0, "<=")
        assert terms == pytest.approx(
            {h: 1.0, ("Generator-p", "g"): 1.0, ("Generator-status", "g"): -P_NOM}
        )
        terms, rhs, sign = _terms(
            n.model, f"operating_reserve{tag}-Generator-ramped-ramp-status", t, "g"
        )
        assert (rhs, sign) == (0.0, "<=")
        assert terms == pytest.approx(
            {h: 1.0, ("Generator-status", "g"): -P_NOM * RAMP * response_min / 60}
        )


def test_an_offline_committable_extendable_ramped_unit_holds_nothing():
    # The status row caps h + p at status·p_nom_max (not the starting p_nom): status 0 holds 0.
    n = _ramped("both", steps_h=(1.0, 1.0, 1.0))
    n.generators.loc["g", "p_nom"] = 1.0
    n.optimize.create_model()
    _fn(n, {"reserve_share_load": 1.0, "reserve_fast_share": 1.0})(n, n.snapshots)
    t = n.snapshots[1]
    for tag in ("", "-fast"):
        terms, rhs, sign = _terms(
            n.model, f"operating_reserve{tag}-Generator-ramped-max-status", t, "g"
        )
        assert (rhs, sign) == (0.0, "<=")
        assert terms == pytest.approx(
            {
                (f"operating_reserve{tag}-Generator-ramped", "g"): 1.0,
                ("Generator-p", "g"): 1.0,
                ("Generator-status", "g"): -P_NOM,
            }
        )


def test_an_extendable_ramped_units_reserve_is_capped_by_its_available_share():
    # p_max_pu 0.5 of p_nom_opt 6 less p 2: g holds at most 1, so dear holds the other 1 of the 2 MW need. The
    # ramp (6·10/60 = 1 p.u.) does not bind.
    n = _ramped("extendable", ramp=6.0, steps_h=(1.0, 1.0, 1.0))
    n.generators.loc["g", ["p_max_pu", "p_nom_max"]] = [0.5, 6.0]
    cfg = {"reserve_share_load": 1.0}
    n = _optimize(n, cfg)
    assert n.generators.p_nom_opt["g"] == pytest.approx(6.0, abs=1e-6)
    assert n.generators.p_nom_opt["dear"] == pytest.approx(1.0, abs=1e-6)


def test_the_fast_block_binds_only_when_held_is_within_slack_of_its_share():
    fast = products_of({"reserve_fast_share": 0.5})[1]
    sns = pd.date_range("2030-01-01", periods=3, freq="h")
    req = pd.Series([4.0, 4.0, 0.0], index=sns)  # fast need 0.5·4 = 2, 2 and 0
    held = pd.Series([0.5 * 2.0, 1.5 * 2.0, 0.0], index=sns)
    out = _product_block(fast, req, held)
    assert [r["binding"] for r in out["per_snapshot"]] == [True, False, False]
    assert out["binding"] == [out["per_snapshot"][0]["snapshot"]]
    assert [r["required_mw"] for r in out["per_snapshot"]] == [2.0, 2.0, 0.0]


def _absorbing(ramp, p_min_pu=-1.0, pv_mw=100.0) -> pypsa.Network:
    """Hour steps with no step length (stores weighting 0), so a finite ramp has no cap; by default g (p_min_pu −1)
    absorbs 8 MW of cheap PV and could swing 16 MW up; the 10 MW reserve need leaves dear nothing to hold."""
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=2, freq="h"))
    n.snapshot_weightings.loc[:, "stores"] = 0.0
    for c in ("gas", "solar"):
        n.add("Carrier", c)
    n.add("Bus", "ac", carrier="AC")
    n.add("Load", "site", bus="ac", p_set=10.0)
    n.add("Generator", "pv", bus="ac", carrier="solar", p_nom=pv_mw)
    n.add(
        "Generator",
        "g",
        bus="ac",
        carrier="gas",
        p_nom=8.0,
        p_min_pu=p_min_pu,
        marginal_cost=10.0,
        ramp_limit_up=ramp,
    )
    n.add(
        "Generator",
        "dear",
        bus="ac",
        carrier="gas",
        p_nom_extendable=True,
        capital_cost=1_000.0,
        marginal_cost=1_000.0,
    )
    return n


@pytest.mark.parametrize(
    "ramp, p_min_pu, pv_mw, p, dear, held",
    [
        # Absorbing: g at −8 holds 8 − (−8) = 16 and dear holds nothing.
        (RAMP, -1.0, 100.0, -8.0, 0.0, 16.0),
        (np.nan, -1.0, 100.0, -8.0, 0.0, 16.0),
        # p_min_pu 0: the PV serves the load, g idles at 0 and holds its 8; dear holds the other 2.
        (RAMP, 0.0, 100.0, 0.0, 2.0, 10.0),
        # Must-run (p_min_pu 0.4) above its minimum: 5 MW of PV leaves g at 5 > 3.2, holding 3; dear holds 7.
        (RAMP, 0.4, 5.0, 5.0, 7.0, 10.0),
    ],
)
def test_a_ramped_unit_without_a_step_length_holds_its_whole_headroom(
    ramp, p_min_pu, pv_mw, p, dear, held
):
    cfg = {"reserve_share_load": 1.0}
    n = _optimize(_absorbing(ramp, p_min_pu, pv_mw), cfg)
    assert n.generators_t.p["g"].tolist() == pytest.approx([p, p])
    assert n.generators.p_nom_opt["dear"] == pytest.approx(dear, abs=1e-6)
    out = operating_reserve_result(n, shares_of(cfg), cfg)
    assert [r["held_mw"] for r in out["per_snapshot"]] == pytest.approx([held, held])


@pytest.mark.parametrize("d, recorded", [(None, 60.0), (45.0, 45.0)])
def test_scuc_with_the_reserve_off_records_the_spinning_duration_it_read(d, recorded):
    # SCUC sustains a battery's response over the spinning duration even with the operating reserve off.
    from tests.test_homer_operating_reserve import _run

    kw = dict(scuc=True, scuc_contingencies=["g1"])
    if d is not None:
        kw["reserve_spinning_duration_min"] = d
    n = _battery_n1()
    # The full solve refuses an unbounded extendable unit.
    n.generators.loc["slow", "p_nom_max"] = 1_000.0
    status, sink, log = _run(n, **kw)
    assert status == "ok", log[-5:]
    assert n.meta["scuc"]["spinning_duration_min"] == recorded
    settings = sink["last_solve_settings"]
    assert settings.get("reserve_spinning_duration_min") == d
    assert not any(k.startswith("reserve_share") for k in settings)
