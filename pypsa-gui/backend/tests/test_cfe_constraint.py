"""DC study chain 24: the minimum hourly-matched carbon-free energy share as
LP rows (`services/solver/cfe_constraint.py`, owner decision DC-CHAIN-D6).

The rows read `cfe_score.definition`, so the share the LP enforces and the
share `/results/cfe_score` reports are the same number: without a PoC export
a binding target reports exactly the target; with one the rows are the
conservative side (the reported score is never below the target).
"""

from __future__ import annotations

import hashlib
import json
import math
import queue
import threading

import numpy as np
import pandas as pd
import pypsa
import pytest
from pydantic import ValidationError

from models.schemas import SolverConfigSchema
from services.pypsa_service import PyPSAService
from services.reliability_goal import goal_free_config
from services.results.cfe_score import compute_cfe_score
from services.solver.cfe_constraint import (
    LABEL,
    MATCHED,
    NEEDS_METER,
    CfeShareRefusal,
    row_name,
    target_of,
    wrap_lp,
)
from services.solver_service import SolverConfig, run_simulation

HOURS = 24
LOAD_MW = 100.0
# Solar shape: 0 at night, 1 from 08:00 to 15:59 (8 h of 24).
PV_PU = np.array([1.0 if 8 <= h < 16 else 0.0 for h in range(HOURS)])
COMMERCIAL = {"poc_link": "import", "export_link": "export"}


def _site(
    *, pv_max: float = 1000.0, grid_load: float = 0.0, freq: str = "h"
) -> pypsa.Network:
    """A site behind its meter: a 100 MW load, extendable PV (clean, dear)
    and a gas genset (cheap) on the site bus; grid import over `import`,
    export over `export` to a grid bus whose own load (``grid_load``) is the
    only thing that can take an export. Free, the site runs on gas and grid
    (score 0); a target buys PV."""
    periods = HOURS * (4 if freq == "15min" else 1)
    idx = pd.date_range("2030-06-01", periods=periods, freq=freq)
    n = pypsa.Network()
    n.set_snapshots(idx)
    if freq == "15min":
        n.snapshot_weightings.loc[:, :] = 0.25
    n.add("Carrier", "solar", co2_emissions=0.0)
    n.add("Carrier", "gas", co2_emissions=0.2)
    n.add("Carrier", "AC")
    for b in ("grid", "site"):
        n.add("Bus", b, carrier="AC")
    n.add("Link", "import", bus0="grid", bus1="site", p_nom=500.0, carrier="AC")
    n.add("Link", "export", bus0="site", bus1="grid", p_nom=500.0, carrier="AC")
    pu = np.repeat(PV_PU, periods // HOURS)
    n.add(
        "Generator",
        "pv",
        bus="site",
        carrier="solar",
        p_nom_extendable=True,
        p_nom_max=pv_max,
        capital_cost=500_000.0,
        p_max_pu=pd.Series(pu, index=idx),
    )
    n.add(
        "Generator", "gas", bus="site", carrier="gas", p_nom=300.0, marginal_cost=40.0
    )
    n.add(
        "Generator",
        "grid_supply",
        bus="grid",
        carrier="gas",
        p_nom=1000.0,
        marginal_cost=1000.0 if grid_load else 50.0,
    )
    n.add("Load", "site_load", bus="site", p_set=LOAD_MW)
    if grid_load:
        n.add("Load", "offtake", bus="grid", p_set=grid_load)
    return n


def _drain(q: queue.SimpleQueue) -> list[str]:
    out: list[str] = []
    while True:
        try:
            out.append(str(q.get_nowait()))
        except queue.Empty:
            return out


_SINK: dict = {}


def _solve(n: pypsa.Network, **cfg_kw):
    cfg_kw.setdefault("commercial", COMMERCIAL)
    PyPSAService.set_network(n)
    q: queue.SimpleQueue = queue.SimpleQueue()
    sink: dict = {}
    status, condition = run_simulation(
        SolverConfig(**cfg_kw),
        n,
        PyPSAService.get_lock(),
        threading.Event(),
        q,
        state_update=lambda **kw: sink.update(kw),
    )
    _SINK.clear()
    _SINK.update(sink)
    return status, condition, _drain(q)


def _score(n, period: str = "_") -> float:
    out = compute_cfe_score(n, SolverConfig(commercial=COMMERCIAL))
    return out["per_period"][period]["score"]


# ── the input ─────────────────────────────────────────────────────────────


@pytest.mark.parametrize("bad", [-0.1, 1.5, float("nan"), float("inf"), "x"])
def test_the_input_rejects_values_outside_0_to_1(bad):
    with pytest.raises(ValidationError):
        SolverConfigSchema(min_cfe_share=bad)


def test_the_input_defaults_off():
    assert SolverConfigSchema().min_cfe_share is None
    assert SolverConfig().min_cfe_share is None
    assert target_of(SolverConfig(min_cfe_share=0.0)) is None


# ── parity with the reported score ────────────────────────────────────────


def test_free_dispatch_starts_below_the_target():
    n = _site()
    assert _solve(n)[0] == "ok"
    assert _score(n) < 0.2


@pytest.mark.parametrize("f", [0.2, 0.3])
def test_a_binding_target_reports_exactly_the_target(f):
    """No export: the rows and the score are the same function, so the
    cheapest plan meets the target with nothing to spare."""
    n = _site()
    status, _, log = _solve(n, min_cfe_share=f)
    assert status == "ok", log
    assert MATCHED in n.model.variables
    assert _score(n) == pytest.approx(f, abs=1e-6)


def test_sub_hourly_rows_are_matched_per_local_hour():
    """Four 15-min rows per hour, weight 0.25: the min is taken over the hour's
    sum, as the score takes it."""
    n = _site(freq="15min")
    status, _, log = _solve(n, min_cfe_share=0.25)
    assert status == "ok", log
    assert _score(n) == pytest.approx(0.25, abs=1e-6)


def test_with_an_export_the_score_is_never_below_the_target():
    """The site exports gas to the grid's own load: the rows take the whole
    export off the clean output (the score takes a pro-rata share), so the
    reported score is at or above the target."""
    n = _site(grid_load=150.0)
    status, _, log = _solve(n, min_cfe_share=0.3)
    assert status == "ok", log
    assert float(n.links_t.p0["export"].sum()) > 1.0, "fixture must export"
    assert _score(n) >= 0.3 - 1e-6


def test_a_grid_carbon_free_share_counts_as_the_score_counts_it():
    from services.commercial import settlement_inputs as SI

    n = _site()
    ref = {"id": "cfe", "version": 1, "hash": "a" * 64, "source": "t"}
    SI.write_reference_series(
        n, {SI.CFE_COLUMN: (np.full(HOURS, 0.25), ref)}, frame=SI.CFE_ATTR
    )
    commercial = {**COMMERCIAL, "grid_cfe_share_ref": ref}
    status, _, log = _solve(n, min_cfe_share=0.4, commercial=commercial)
    assert status == "ok", log
    out = compute_cfe_score(n, SolverConfig(commercial=commercial))
    assert out["per_period"]["_"]["grid_clean_mwh"] > 0
    assert out["per_period"]["_"]["score"] == pytest.approx(0.4, abs=1e-6)


# ── infeasible: a refusal that names the target ───────────────────────────


def test_an_unreachable_target_is_infeasible_and_names_the_target():
    n = _site(pv_max=10.0)  # 80 MWh of PV against 2,400 MWh of load
    status, condition, log = _solve(n, min_cfe_share=0.9)
    assert status != "ok" and "infeasible" in str(condition).lower()
    hints = [line for line in log if line.startswith("[INFEASIBLE]")]
    assert any(
        LABEL in line and "90 %" in line and row_name(None) in line for line in hints
    ), "\n".join(log)


def test_a_target_without_the_meter_is_refused_by_name():
    with pytest.raises(CfeShareRefusal) as exc:
        wrap_lp(_site(), None, SolverConfig(min_cfe_share=0.5))
    assert exc.value.code == NEEDS_METER
    assert LABEL in str(exc.value) and "50 %" in str(exc.value)


def test_validation_refuses_rolling_and_a_missing_meter():
    from services.validation_service import _check_min_cfe_share

    codes = {
        i.code if hasattr(i, "code") else i["code"]
        for i in _check_min_cfe_share(
            SolverConfig(min_cfe_share=0.5, solve_strategy="rolling")
        )
    }
    assert codes == {"min_cfe_share_unsupported_strategy", NEEDS_METER}
    assert (
        _check_min_cfe_share(SolverConfig(min_cfe_share=0.5, commercial=COMMERCIAL))
        == []
    )
    assert _check_min_cfe_share(SolverConfig()) == []


# ── off, rows, fingerprints ───────────────────────────────────────────────


@pytest.mark.parametrize("f", [None, 0.0, float("inf"), float("nan")])
def test_off_leaves_the_lp_untouched(f):
    sentinel = object()
    assert wrap_lp(_site(), sentinel, SolverConfig(min_cfe_share=f)) is sentinel


def test_one_row_per_investment_period():
    n = _site()
    n.set_investment_periods([2030, 2035])
    cfg = SolverConfig(
        min_cfe_share=0.5, multi_investment_periods=True, commercial=COMMERCIAL
    )
    n.optimize.create_model(multi_investment_periods=True)
    wrap_lp(n, None, cfg)(n, n.snapshots)
    names = set(n.model.constraints)
    assert {row_name(2030), row_name(2035)} <= names
    assert row_name(None) not in names
    # One matched variable per (period, local hour).
    assert n.model.variables[MATCHED].shape == (2 * HOURS,)


def test_multi_period_targets_hold_per_period():
    n = _site()
    n.set_investment_periods([2030, 2035])
    status, _, log = _solve(n, min_cfe_share=0.3, multi_investment_periods=True)
    assert status == "ok", log
    out = compute_cfe_score(n, SolverConfig(commercial=COMMERCIAL))
    for key in ("2030", "2035"):
        assert out["per_period"][key]["score"] >= 0.3 - 1e-6


def _cfg_sha(cfg) -> str:
    return hashlib.sha256(
        json.dumps(goal_free_config(cfg), sort_keys=True, default=str).encode()
    ).hexdigest()


@pytest.mark.parametrize("f", [None, 0.0])
def test_off_keeps_the_fingerprint_input(f):
    assert _cfg_sha(SolverConfig(min_cfe_share=f)) == _cfg_sha(SolverConfig())


def test_a_target_changes_the_fingerprint_input():
    assert _cfg_sha(SolverConfig(min_cfe_share=0.6)) != _cfg_sha(SolverConfig())


def test_solve_settings_carry_the_target_only_when_on():
    assert _solve(_site())[0] == "ok"
    assert "min_cfe_share" not in _SINK["last_solve_settings"]
    assert _solve(_site(), min_cfe_share=0.2)[0] == "ok"
    assert _SINK["last_solve_settings"]["min_cfe_share"] == 0.2


# ── GK A (42) conditions: one definition, every term ──────────────────────


from services.adequacy.slack import DC_CURTAILMENT_CARRIER, DC_CURTAILMENT_PREFIX  # noqa: E402
from services.commercial import lp_bindings as _lp  # noqa: E402
from services.commercial import settlement_inputs as SI  # noqa: E402
from services.results.cfe_score import definition, hour_keys  # noqa: E402
from services.solver import cfe_constraint as CC  # noqa: E402

REF = {"id": "cfe", "version": 1, "hash": "a" * 64, "source": "t"}


def _rounded(x):
    if isinstance(x, float):
        return round(x, 9)
    if isinstance(x, dict):
        return {k: _rounded(v) for k, v in x.items()}
    if isinstance(x, list):
        return [_rounded(v) for v in x]
    return x


def _digest(payload) -> str:
    return hashlib.sha256(
        json.dumps(_rounded(payload), sort_keys=True).encode()
    ).hexdigest()


def _rich_billing_site():
    """The billing tests' hand-dispatched site plus a pay-as-produced and a
    baseload off-site PPA, an on-site asset sold under a PPA and a grid share."""
    from tests.test_results_billing import _cfe_site, _cfg

    n = _cfe_site()[0]
    n.add("Bus", "farm", carrier="AC")
    n.add("Generator", "wind_farm", bus="farm", carrier="solar", p_nom=10.0)
    n.add("Generator", "wind_b", bus="farm", carrier="solar", p_nom=10.0)
    n.generators_t.p["wind_farm"] = np.full(96, 5.0)
    n.generators_t.p["wind_b"] = np.linspace(0, 8, 96)
    SI.write_reference_series(
        n, {SI.CFE_COLUMN: (np.linspace(0.2, 0.6, 96), REF)}, frame=SI.CFE_ATTR
    )
    party = {"price": 40.0, "tenor_years": 10}
    ppas = [
        {
            "type": "ppa",
            "id": "vppa",
            "kind": "pay_as_produced",
            "seller": "Wind BV",
            "buyer": "site",
            "asset_ids": ["wind_farm"],
            **party,
        },
        {
            "type": "ppa",
            "id": "base",
            "kind": "baseload",
            "baseload_mw": 3.0,
            "seller": "Wind BV",
            "buyer": "site",
            "asset_ids": ["wind_b"],
            **party,
        },
        {
            "type": "ppa",
            "id": "sold",
            "kind": "pay_as_produced",
            "seller": "site",
            "buyer": "Other",
            "asset_ids": ["pv"],
            **party,
        },
    ]
    return n, _cfg(grid_cfe_share_ref=REF, contracts=ppas)


def _before_converters(payload: dict) -> dict:
    """``payload`` without the converters' figures, which these all-electric sites leave at 0."""
    assert payload.pop("words") == []
    for v in payload["per_period"].values():
        for k in ("converter_draw_mwh", "returned_mwh", "not_used_mwh"):
            assert v.pop(k) == 0.0
    return payload


def test_the_refactored_score_is_master_s_payload():
    """C2: the digests are master's (c1cd86cb) `compute_cfe_score` on the
    same fixtures, floats rounded to 1e-9."""
    from tests.test_results_billing import _cfe_site, _cfg

    assert _digest(_before_converters(compute_cfe_score(_cfe_site()[0], _cfg()))) == (
        "710d4f9f3afa0f996ed60d254564c0cbeeac9e8c305ebd97bcc750cd62f4a7ce"
    )
    assert _digest(_before_converters(compute_cfe_score(*_rich_billing_site()))) == (
        "b366008e6afd91e67ab8edcbf94cc08c8cf5c2b58c139a9a673cdf26506053ef"
    )


def test_lp_slacks_are_not_clean_supply():
    n = _site()
    n.add("Carrier", DC_CURTAILMENT_CARRIER)  # PyPSA's default co2_emissions: 0
    n.add(
        "Generator",
        f"{DC_CURTAILMENT_PREFIX}cooling",
        bus="site",
        carrier=DC_CURTAILMENT_CARRIER,
        p_nom=10.0,
    )
    n.add("Generator", "__voll_x", bus="site", carrier="solar", p_nom=10.0)
    d = definition(n, _lp._parse(COMMERCIAL))
    assert d.onsite_clean == ["pv"]
    assert f"{DC_CURTAILMENT_PREFIX}cooling" not in d.onsite


@pytest.mark.parametrize("tz", [None, "Asia/Kolkata"])
def test_sub_hourly_snapshots_group_into_the_score_s_local_hours(tz):
    """C3: the rows' hour groups are the score's local-hour keys, per period."""
    n = _site(freq="15min")
    n.set_investment_periods([2030, 2035])
    codes, group_period, periods = CC._groups(n.snapshots, tz)
    keys = hour_keys(n.snapshots, tz)
    per = n.snapshots.get_level_values(0)
    pairs = list(zip(per, keys))
    assert len(set(codes)) == len(set(pairs)) == len(group_period)
    for code in set(codes):
        members = {pairs[i] for i in np.flatnonzero(codes == code)}
        assert len(members) == 1
        assert group_period[code] == next(iter(members))[0]
    assert periods == [2030, 2035]
    # A +05:30 zone splits each UTC hour across two local hours.
    assert len(group_period) == (2 * (HOURS + 1) if tz else 2 * HOURS)


def test_off_site_and_baseload_ppas_count_and_a_sold_asset_does_not():
    """Parity with the PPA terms: an off-site pay-as-produced asset, a baseload
    volume and an on-site asset the site sells (not credited)."""
    n = _site()
    n.add("Bus", "farm", carrier="AC")
    n.add("Link", "farm_line", bus0="farm", bus1="grid", p_nom=100.0, carrier="AC")
    n.add("Generator", "wind_farm", bus="farm", carrier="solar", p_nom=5.0)
    n.add("Generator", "wind_b", bus="farm", carrier="solar", p_nom=5.0)
    n.add(
        "Generator",
        "pv_sold",
        bus="site",
        carrier="solar",
        p_nom=40.0,
        p_max_pu=pd.Series(PV_PU, index=n.snapshots),
    )
    party = {"price": 40.0, "tenor_years": 10}
    commercial = {
        **COMMERCIAL,
        "contracts": [
            {
                "type": "ppa",
                "id": "vppa",
                "kind": "pay_as_produced",
                "seller": "Wind BV",
                "buyer": "site",
                "asset_ids": ["wind_farm"],
                **party,
            },
            {
                "type": "ppa",
                "id": "base",
                "kind": "baseload",
                "baseload_mw": 3.0,
                "seller": "Wind BV",
                "buyer": "site",
                "asset_ids": ["wind_b"],
                **party,
            },
            {
                "type": "ppa",
                "id": "sold",
                "kind": "pay_as_produced",
                "seller": "site",
                "buyer": "Other",
                "asset_ids": ["pv_sold"],
                **party,
            },
        ],
    }
    status, _, log = _solve(n, min_cfe_share=0.3, commercial=commercial)
    assert status == "ok", log
    out = compute_cfe_score(n, SolverConfig(commercial=commercial))
    per = out["per_period"]["_"]
    assert per["offsite_ppa_mwh"] == pytest.approx(
        float(n.generators_t.p["wind_farm"].sum()) + 3.0 * HOURS, abs=1e-6
    )
    assert per["offsite_ppa_mwh"] > 3.0 * HOURS
    assert per["score"] == pytest.approx(0.3, abs=1e-6)
    assert float(n.generators_t.p["pv_sold"].sum()) > 1.0  # it ran, uncredited
    assert any("no grid carbon-free share" in line for line in log), log


def test_sub_hourly_grid_share_in_a_local_timezone_binds_exactly():
    n = _site(freq="15min")
    SI.write_reference_series(
        n, {SI.CFE_COLUMN: (np.linspace(0.1, 0.5, 4 * HOURS), REF)}, frame=SI.CFE_ATTR
    )
    commercial = {**COMMERCIAL, "grid_cfe_share_ref": REF, "timezone": "Asia/Kolkata"}
    status, _, log = _solve(n, min_cfe_share=0.35, commercial=commercial)
    assert status == "ok", log
    out = compute_cfe_score(n, SolverConfig(commercial=commercial))["per_period"]["_"]
    assert out["grid_clean_mwh"] > 0
    assert out["hours"] == HOURS + 1
    assert out["score"] == pytest.approx(0.35, abs=1e-6)


def _storage_exporter() -> pypsa.Network:
    """15-min, no gas on site: PV charges a battery by day; the grid's own
    load is dear to serve from the grid, so the battery exports at night."""
    n = _site(freq="15min", grid_load=20.0)
    n.remove("Generator", "gas")
    # The PoC takes exports only at night (a grid-side limit).
    night = np.repeat(PV_PU, 4) == 0
    n.links_t.p_max_pu["export"] = pd.Series(night.astype(float), index=n.snapshots)
    n.add("Carrier", "battery", co2_emissions=0.0)
    n.add(
        "StorageUnit",
        "bess",
        bus="site",
        carrier="battery",
        p_nom=200.0,
        max_hours=20.0,
        cyclic_state_of_charge=True,
    )
    return n


def test_a_night_export_from_storage_stays_feasible_and_lowers_its_hour():
    """GK A addendum (1): an hour that exports with no clean supply has a
    negative matched_h at the optimum (clean_h − export_h); the solve stays
    feasible and the reported score is at or above the target."""
    n = _storage_exporter()
    status, _, log = _solve(n, min_cfe_share=0.1)
    assert status == "ok", log
    assert _score(n) >= 0.1 - 1e-6
    exp = n.links_t.p0["export"].to_numpy()
    pv = n.generators_t.p["pv"].to_numpy()
    by_hour = (0.25 * exp).reshape(HOURS, 4).sum(axis=1)
    clean_by_hour = (0.25 * pv).reshape(HOURS, 4).sum(axis=1)
    night = [h for h in range(HOURS) if clean_by_hour[h] < 1e-9 and by_hour[h] > 1.0]
    assert night, "fixture must export at night"
    matched = n.model.variables[MATCHED].solution.to_numpy()
    for h in night:
        assert matched[h] == pytest.approx(-by_hour[h], abs=1e-6)
        assert matched[h] < 0


def _optimize_with_rows(n, cfg):
    n.optimize(
        extra_functionality=wrap_lp(n, None, cfg),
        solver_name="highs",
        include_objective_constant=False,
    )
    return n


def test_dc_curtailment_lowers_the_load_and_is_no_clean_supply():
    """The cooling load less its curtailment generator is the load the rows
    match; the curtailment generator itself is no clean supply."""
    n = _site()
    n.add("Load", "cooling", bus="site", p_set=20.0)
    n.add("Carrier", DC_CURTAILMENT_CARRIER)
    gen = f"{DC_CURTAILMENT_PREFIX}cooling"
    n.add(
        "Generator",
        gen,
        bus="site",
        carrier=DC_CURTAILMENT_CARRIER,
        p_nom=20.0,
        marginal_cost=30.0,
    )
    f = 0.3
    _optimize_with_rows(n, SolverConfig(min_cfe_share=f, commercial=COMMERCIAL))
    curt = n.generators_t.p[gen].to_numpy()
    assert curt.sum() > 1.0, "fixture must curtail"
    load = LOAD_MW + 20.0 - curt
    clean = n.generators_t.p["pv"].to_numpy()
    share = float(np.minimum(load, clean).sum() / load.sum())
    assert share == pytest.approx(f, abs=1e-6)


def test_multi_period_rows_split_by_period():
    """Periods differ (2035's load is 50 % higher): each period's row holds on
    its own hours, and the tighter one binds."""
    n = _site()
    n.set_investment_periods([2030, 2035])
    per = n.snapshots.get_level_values(0)
    n.loads_t.p_set["site_load"] = np.where(per == 2035, 1.5 * LOAD_MW, LOAD_MW)
    status, _, log = _solve(n, min_cfe_share=0.3, multi_investment_periods=True)
    assert status == "ok", log
    out = compute_cfe_score(n, SolverConfig(commercial=COMMERCIAL))["per_period"]
    scores = [out[k]["score"] for k in ("2030", "2035")]
    assert min(scores) == pytest.approx(0.3, abs=1e-6)
    assert all(s >= 0.3 - 1e-6 for s in scores)


def test_no_clean_supply_at_full_target_names_the_target_and_the_shortfall():
    """C7: f = 1 with no clean supply at all."""
    n = _site()
    n.remove("Generator", "pv")
    status, _, log = _solve(n, min_cfe_share=1.0)
    assert status != "ok"
    hints = [line for line in log if line.startswith("[INFEASIBLE]")]
    line = next(x for x in hints if LABEL in x)
    assert (
        f"{LABEL}: 100 % hourly-matched" in line and f"(row {row_name(None)})" in line
    )
    assert "needs 2,400 MWh of the site's 2,400 MWh" in line
    assert "at most 0 MWh, so it is 2,400 MWh short." in line


def test_the_hint_counts_what_the_clean_supply_could_match():
    n = _site(pv_max=10.0)  # 8 h × 10 MW of PV
    _solve(n, min_cfe_share=0.9)
    lines = CC.infeasibility_lines(
        n, SolverConfig(min_cfe_share=0.9, commercial=COMMERCIAL)
    )
    assert len(lines) == 1
    assert "needs 2,160 MWh of the site's 2,400 MWh" in lines[0]
    assert "at most 80 MWh, so it is 2,080 MWh short." in lines[0]
    assert CC.max_matched_mwh(_site(), SolverConfig(commercial=COMMERCIAL)) == {
        None: 800.0
    }
    uncapped = _site(pv_max=math.inf)
    assert CC.max_matched_mwh(uncapped, SolverConfig(commercial=COMMERCIAL)) == {
        None: 800.0
    }


def test_the_hint_quotes_mwh_in_four_significant_figures():
    """UX 39: four significant figures, thousands separators, no trailing ".0"
    and no exponent (GK A: pin a value of 1e7 or more)."""
    from services.solver.cfe_constraint import _mwh

    values = (
        0.0,
        80.0,
        2400.0,
        2080.04,
        12345.6,
        1234567.0,
        0.5,
        1.23456,
        99.99,
        9999.5,
        -2400.0,
        1e7,
        12345678.0,
        0.00004,
        1e-9,
        math.inf,
        math.nan,
    )
    assert [_mwh(x) for x in values] == [
        "0",
        "80",
        "2,400",
        "2,080",
        "12,350",
        "1,235,000",
        "0.5",
        "1.235",
        "99.99",
        "10,000",
        "-2,400",
        "10,000,000",
        "12,350,000",
        "0.00004",
        "0.000000001",
        "inf",
        "nan",
    ]
    assert _mwh(12349.0, 5) == "12,349"


def _hint(monkeypatch, target, demand, can):
    """The one hint line for a site with ``demand`` MWh of load whose clean
    supply can match ``can`` MWh, the rows built at ``target``."""
    from types import SimpleNamespace

    n = SimpleNamespace(**{CC._BUILT: {"target": target, "demand": {None: demand}}})
    monkeypatch.setattr(CC, "max_matched_mwh", lambda n, cfg: {None: can})
    lines = CC.infeasibility_lines(
        n, SolverConfig(min_cfe_share=target, commercial=COMMERCIAL)
    )
    assert len(lines) == 1
    return lines[0]


@pytest.mark.parametrize("gap", [0.00004, 1e-9])
def test_a_shortfall_inside_the_solver_tolerance_is_not_called_short(monkeypatch, gap):
    """GK A: a shortfall at or below 1e-6 of the need is inside the solver's
    feasibility tolerance, so the hint never reads "0 MWh short"."""
    line = _hint(monkeypatch, 0.9, 2400.0, 2160.0 - gap)
    assert "needs 2,160 MWh of the site's 2,400 MWh" in line
    assert "can match at most 2,160 MWh. Lower the target" in line
    assert "short" not in line


def test_a_shortfall_of_exactly_the_tolerance_is_not_called_short(monkeypatch):
    """The edge of the tolerance: a shortfall of exactly 1e-6 of the need is
    inside it; just above it is short."""
    assert "short" not in _hint(monkeypatch, 0.5, 2e6, 1e6 - 1.0)
    assert "so it is 1.5 MWh short." in _hint(monkeypatch, 0.5, 2e6, 1e6 - 1.5)


def test_equal_values_keep_four_figures():
    assert CC._figures_apart(12349.0, 12349.0) == 4
    assert CC._figures_apart(12349.0, 12346.0) == 5


def test_a_need_and_reach_that_round_alike_print_apart(monkeypatch):
    """GK A: a need of 12,349 against a reach of 12,346 never reads "12,350"
    twice; the site's load takes the same figures."""
    line = _hint(monkeypatch, 0.5, 24698.0, 12346.0)
    assert "needs 12,349 MWh of the site's 24,698 MWh" in line
    assert "can match at most 12,346 MWh, so it is 3 MWh short." in line
    full = _hint(monkeypatch, 1.0, 2160.0, 2159.99)
    assert "needs 2,160 MWh of the site's 2,160 MWh" in full
    assert "can match at most 2,159.99 MWh, so it is 0.01 MWh short." in full


def test_the_hint_is_empty_when_off():
    assert CC.infeasibility_lines(_site(), SolverConfig(commercial=COMMERCIAL)) == []


def test_the_rows_run_after_the_wrapped_function():
    n = _site()
    n.optimize.create_model()
    seen = []
    fn = wrap_lp(
        n,
        lambda net, sns: seen.append(MATCHED in net.model.variables),
        SolverConfig(min_cfe_share=0.5, commercial=COMMERCIAL),
    )
    fn(n, n.snapshots)
    assert seen == [False]
    assert MATCHED in n.model.variables and row_name(None) in n.model.constraints


def test_an_off_solve_adds_no_rows_and_no_variables():
    n = _site()
    assert _solve(n, min_cfe_share=0.0)[0] == "ok"
    assert MATCHED not in n.model.variables
    assert not [c for c in n.model.constraints if str(c).startswith(CC.ROW)]


def test_an_unknown_load_is_refused_not_read_as_zero():
    n = _site()
    p = pd.Series(LOAD_MW, index=n.snapshots)
    p.iloc[3] = np.nan
    n.loads_t.p_set["site_load"] = p
    n.optimize.create_model()
    with pytest.raises(CfeShareRefusal) as exc:
        wrap_lp(n, None, SolverConfig(min_cfe_share=0.5, commercial=COMMERCIAL))(
            n, n.snapshots
        )
    assert exc.value.code == CC.LOAD_UNKNOWN


def test_the_sizing_loop_refuses_the_target_by_name():
    from services.adequacy.sizing_loop_runner import refusals

    assert not any("carbon-free" in x for x in refusals(SolverConfig()))
    lines = [x for x in refusals(SolverConfig(min_cfe_share=0.4)) if "carbon-free" in x]
    assert len(lines) == 1 and "40 % hourly matched" in lines[0]


# ── GK A (43) review of 5aa8cdf ───────────────────────────────────────────


def test_a_stored_share_above_one_is_dropped_on_load():
    """D2: a stored 1.5 is named and dropped (the target is then off), as the
    renewable fraction's is."""
    from services.reliability_goal import invalid_goal_fields

    assert invalid_goal_fields({"min_cfe_share": 1.5}) == {"min_cfe_share": 1.5}
    assert invalid_goal_fields({"min_cfe_share": 0.5}) == {}


@pytest.mark.parametrize("bad", [1.5, -0.2])
def test_a_hand_made_share_outside_0_to_1_is_refused_never_clamped(bad):
    """N1."""
    from services.adequacy.sizing_loop_runner import refusals
    from services.validation_service import _check_min_cfe_share

    cfg = SolverConfig(min_cfe_share=bad, commercial=COMMERCIAL)
    with pytest.raises(CfeShareRefusal) as exc:
        target_of(cfg)
    assert exc.value.code == CC.INVALID and LABEL in str(exc.value)
    issues = _check_min_cfe_share(cfg)
    assert [getattr(i, "code", None) or i["code"] for i in issues] == [CC.INVALID]
    assert any(LABEL in x for x in refusals(cfg))


def test_the_grid_share_is_read_on_the_solved_snapshots():
    """N3: the rows read the grid share on the snapshots the LP solves."""
    n = _site()
    SI.write_reference_series(
        n, {SI.CFE_COLUMN: (np.full(HOURS, 0.5), REF)}, frame=SI.CFE_ATTR
    )
    commercial = {**COMMERCIAL, "grid_cfe_share_ref": REF}
    status, _, log = _solve(n, min_cfe_share=0.4, commercial=commercial)
    assert status == "ok", log
    assert not any("no grid carbon-free share" in line for line in log), log


def test_the_reach_counts_import_capacity_times_the_grid_share():
    n = _site()
    n.remove("Generator", "pv")
    SI.write_reference_series(
        n, {SI.CFE_COLUMN: (np.full(HOURS, 0.1), REF)}, frame=SI.CFE_ATTR
    )
    cfg = SolverConfig(commercial={**COMMERCIAL, "grid_cfe_share_ref": REF})
    # 500 MW of import × 10 % = 50 MW clean each hour, of a 100 MW load.
    assert CC.max_matched_mwh(n, cfg) == {None: pytest.approx(50.0 * HOURS)}


def test_the_reach_counts_an_import_within_its_connection_schedule():
    """E8-12: a fixed link too. An hour without a value keeps the 500 MW."""
    n = _site()
    n.remove("Generator", "pv")
    SI.write_reference_series(
        n, {SI.CFE_COLUMN: (np.full(HOURS, 0.1), REF)}, frame=SI.CFE_ATTR
    )
    mw = np.full(HOURS, 30.0)
    mw[0] = np.nan
    links = [x for x in n.links.index if n.links.at[x, "p_nom"] == 500.0]
    n.links_t["eh_energization_mw"] = pd.DataFrame(
        {x: mw for x in links}, index=n.snapshots
    )
    cfg = SolverConfig(commercial={**COMMERCIAL, "grid_cfe_share_ref": REF})
    assert CC.max_matched_mwh(n, cfg) == {None: pytest.approx(50.0 + 3.0 * (HOURS - 1))}
    # Its own limit counts where it is lower: 20 MW.
    n.links.loc[links, "p_max_pu"] = 0.04
    assert CC.max_matched_mwh(n, cfg) == {None: pytest.approx(2.0 * HOURS)}


def test_a_hint_before_the_rows_were_built_still_names_the_target():
    lines = CC.infeasibility_lines(
        _site(), SolverConfig(min_cfe_share=0.7, commercial=COMMERCIAL)
    )
    assert len(lines) == 1 and "70 %" in lines[0] and "could not be met" in lines[0]


def test_the_score_does_not_count_a_slack_left_in_the_network_as_clean():
    """N4: a slack generator still in a solved network is no clean supply
    in the reported score either."""
    from tests.test_results_billing import _cfe_site, _cfg

    n = _cfe_site()[0]
    before = compute_cfe_score(n, _cfg())["per_period"]["_"]
    n.add("Carrier", DC_CURTAILMENT_CARRIER)
    gen = f"{DC_CURTAILMENT_PREFIX}cooling"
    n.add("Generator", gen, bus="site", carrier=DC_CURTAILMENT_CARRIER, p_nom=50.0)
    n.generators_t.p[gen] = 30.0
    after = compute_cfe_score(n, _cfg())
    assert gen not in after["onsite_clean_generators"]
    assert after["per_period"]["_"] == before


def test_the_failure_card_hint_says_the_cause_then_the_reach():
    """UX 39: short sentences, cause first, "90 %"; the card keeps the reach
    and drops the row name and the advice."""
    n = _site(pv_max=10.0)
    status, _, _ = _solve(n, min_cfe_share=0.9)
    assert status != "ok"
    hints = [
        h for h in _SINK["last_failure"]["constraint_hints"] if h["constraint"] == LABEL
    ]
    assert hints == [
        {
            "constraint": LABEL,
            "setting": "goal",
            "text": "90 % hourly-matched carbon-free energy needs 2,160 MWh of the site's "
            "2,400 MWh met by carbon-free supply in the same hour. Carbon-free "
            "supply can match at most 80 MWh, so it is 2,080 MWh short.",
        }
    ]
