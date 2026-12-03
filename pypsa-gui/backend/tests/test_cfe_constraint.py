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
        LABEL in line and "90%" in line and row_name(None) in line for line in hints
    ), "\n".join(log)


def test_a_target_without_the_meter_is_refused_by_name():
    with pytest.raises(CfeShareRefusal) as exc:
        wrap_lp(_site(), None, SolverConfig(min_cfe_share=0.5))
    assert exc.value.code == NEEDS_METER
    assert LABEL in str(exc.value) and "50%" in str(exc.value)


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
