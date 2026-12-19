"""
DC 20 follow-up (c): the firm-power k travels through issue 17's RAM exchange into the sizing loop
(`.scratch/dc-template-study-chain/issues/20-firm-power-and-availability-constraints-in-plannin.md`, GK A (61)
P1-P7). The RAM stage's firm-floor row carries its N-k count `k`; the stage record validates it; the sizing loop
raises `firm_power_k` to it (`coupling.with_ram_k`), never lowers it, and its result carries each period's k and
loss from the verdict round. Generic engineering and round illustrative numbers only (SAGC-1).
"""

from __future__ import annotations

import dataclasses
import types
import warnings

import pandas as pd
import pypsa
import pytest

from services.adequacy import ram_exchange as X
from services.adequacy import sizing_loop_runner as slr
from services.adequacy.coupling import with_ram_k
from services.solver import firm_power as F
from services.solver_service import SolverConfig
from services.study_chain import record as R
from tests.test_ram_exchange import NAMES, THREE, _model
from tests.test_sizing_loop_runner import _config, _inputs, _tiny

SRC = "RAM run ram.json#r1"


def _floor(k=1, *, run="ram.json#r1", **extra) -> dict:
    row = {
        "key": R.FIRM_FLOOR,
        "direction": "floor",
        "value": 20.0,
        "source": SRC,
        "run": run,
        **extra,
    }
    if k is not None:
        row["k"] = k
    return row


# ── P1: the record carries k on the firm-floor row ────────────────────────────────────────────────


def test_the_ram_exchange_ships_its_k_on_the_floor_row():
    ex = X.constraints_out(_model(THREE, 40.0), NAMES, 0.99, "ram.json#r7")
    row = X.floor_row(ex["rows"])
    assert row["k"] == ex["floor"]["k"] and row["value"] == ex["floor"]["cover_mw"]
    assert R._constraint(row) == row


def test_a_floor_row_without_k_keeps_its_bytes():
    old = {
        "key": R.FIRM_FLOOR,
        "direction": "floor",
        "value": 20.0,
        "source": SRC,
        "run": "ram.json#r1",
    }
    assert R._constraint(old) == {
        "key": "firm_cover_mw",
        "direction": "floor",
        "value": 20.0,
        "source": SRC,
        "run": "ram.json#r1",
    }


def test_a_floor_row_with_k_keeps_it():
    assert R._constraint(_floor(2)) == {
        "key": "firm_cover_mw",
        "direction": "floor",
        "value": 20.0,
        "source": SRC,
        "k": 2,
        "run": "ram.json#r1",
    }


@pytest.mark.parametrize("bad", [-1, True, False, 1.0, "1", None, [1]])
def test_a_k_that_is_not_a_whole_count_is_refused_by_name(bad):
    with pytest.raises(
        R.StageRecordError,
        match=r"firm_cover_mw\.k must be a whole number of units >= 0, got",
    ):
        R._constraint({**_floor(None), "k": bad})


# ── P2, P3: with_ram_k raises k, never lowers it, and says what it did ────────────────────────────


def test_a_ram_k_above_the_setting_raises_it():
    cfg = SolverConfig()
    out, applied = with_ram_k(cfg, [_floor(1)])
    assert out.firm_power_k == 1 and cfg.firm_power_k is None
    assert applied == {
        "run": "ram.json#r1",
        "source": SRC,
        "ram_k": 1,
        "existing_k": None,
        "firm_power_k": 1,
        "kept_existing": False,
        "note": None,
    }


def test_a_ram_k_at_the_settings_cap_is_applied():
    out, applied = with_ram_k(SolverConfig(), [_floor(20)])
    assert out.firm_power_k == 20 and applied["firm_power_k"] == 20


def test_the_setting_and_the_ram_path_share_the_cap_of_20():
    import pydantic

    from models.schemas import SolverConfigSchema

    assert SolverConfigSchema(firm_power_k=20).firm_power_k == 20
    with pytest.raises(pydantic.ValidationError, match="less than or equal to 20"):
        SolverConfigSchema(firm_power_k=21)


def test_a_ram_k_above_the_settings_cap_is_refused_by_name():
    """GK A (61) nit on #2904: the setting caps k at 20; a RAM k above it is refused, never applied
    past the cap the user could not have set."""
    with pytest.raises(
        X.RamExchangeError,
        match=r"the RAM record's k=21 is above the firm-power k cap of 20 \(run ram.json#r1\)",
    ):
        with_ram_k(SolverConfig(firm_power_k=2), [_floor(21)])


def test_a_higher_setting_is_kept():
    cfg = SolverConfig(firm_power_k=2)
    out, applied = with_ram_k(cfg, [_floor(1)])
    assert out is cfg
    assert applied == {
        "run": "ram.json#r1",
        "source": SRC,
        "ram_k": 1,
        "existing_k": 2,
        "firm_power_k": 2,
        "kept_existing": True,
        "note": None,
    }


@pytest.mark.parametrize("existing", [None, 0])
def test_a_ram_k_of_zero_leaves_the_config_as_it_is(existing):
    cfg = SolverConfig(firm_power_k=existing)
    out, applied = with_ram_k(cfg, [_floor(0)])
    assert out is cfg and out.firm_power_k is existing and not F.enabled(out)
    assert applied == {
        "run": "ram.json#r1",
        "source": SRC,
        "ram_k": 0,
        "existing_k": existing,
        "firm_power_k": existing,
        "kept_existing": True,
        "note": None,
    }


def test_an_old_record_without_k_applies_nothing_and_says_so():
    cfg = SolverConfig()
    out, applied = with_ram_k(cfg, [_floor(None)])
    assert out is cfg
    assert applied == {
        "run": "ram.json#r1",
        "source": SRC,
        "ram_k": None,
        "existing_k": None,
        "firm_power_k": None,
        "kept_existing": True,
        "note": "no k in the RAM record",
    }


def test_no_floor_row_is_no_change():
    cfg = SolverConfig(firm_power_k=1)
    assert with_ram_k(cfg, []) == (cfg, None)
    derate = {
        "key": R.DERATE,
        "direction": "derate",
        "target": "g",
        "value": 0.9,
        "source": SRC,
        "run": "ram.json#r1",
    }
    out, applied = with_ram_k(cfg, [derate])
    assert out is cfg and applied is None


def test_two_floor_rows_are_refused_by_name():
    with pytest.raises(
        X.RamExchangeError,
        match=r"one firm_cover_mw row, these rows hold several \(run ram.json#r1\)",
    ):
        with_ram_k(SolverConfig(), [_floor(1), _floor(2)])


def test_a_row_without_a_run_beside_a_cited_run_is_refused():
    with pytest.raises(
        X.RamExchangeError, match="one run, these rows cite no run, ram.json#r1"
    ):
        with_ram_k(SolverConfig(), [_floor(1), {**_floor(None), "run": None}])


@pytest.mark.parametrize("bad", ["1", 1.5, True, -1])
def test_with_ram_k_refuses_a_bad_k_in_the_records_words(bad):
    with pytest.raises(
        R.StageRecordError,
        match=r"firm_cover_mw\.k must be a whole number of units >= 0",
    ):
        with_ram_k(SolverConfig(), [{**_floor(None), "k": bad}])


def test_rows_from_two_runs_are_refused_by_name():
    derate = {
        "key": R.DERATE,
        "direction": "derate",
        "target": "g",
        "value": 0.9,
        "source": SRC,
        "run": "r2",
    }
    with pytest.raises(
        X.RamExchangeError, match="one run, these rows cite r2, ram.json#r1"
    ):
        with_ram_k(SolverConfig(), [_floor(1), derate])


def test_a_bad_k_already_set_is_refused_before_any_max():
    with pytest.raises(F.FirmPowerRefusal, match="firm_power_k must be a whole number"):
        with_ram_k(SolverConfig(firm_power_k=1.5), [_floor(1)])


# ── P5: a sizing-loop run carries k per period from the verdict round ─────────────────────────────


def _vintages(gensets: int = 3) -> pypsa.Network:
    """Two periods. Three (by default) 10 MW gensets from 2025 serve 20 MW; a 30 MW module may be built from 2040 only."""
    n = pypsa.Network()
    n.set_snapshots(
        pd.MultiIndex.from_product(
            [[2030, 2040], pd.date_range("2030-01-01", periods=2, freq="h")]
        )
    )
    n.investment_periods = [2030, 2040]
    n.add("Carrier", ["AC", "gas"])
    n.add("Bus", "site", carrier="AC")
    n.add("Load", "it", bus="site", p_set=20.0)
    for i in range(gensets):
        n.add(
            "Generator",
            f"genset_{i + 1}",
            bus="site",
            carrier="gas",
            p_nom=10.0,
            build_year=2025,
            lifetime=50,
            marginal_cost=100.0,
        )
    n.add(
        "Generator",
        "big_2040",
        bus="site",
        carrier="gas",
        p_nom_extendable=True,
        p_nom_mod=30.0,
        p_nom_max=30.0,
        build_year=2040,
        lifetime=30,
        capital_cost=1_000.0,
        marginal_cost=50.0,
    )
    return n


def _vintage_run(monkeypatch, cfg, rows, gensets: int = 3):
    """The real runner around a solve of `_vintages` with the firm-power rule the runner's config asks for; the
    campus checks are out of this test (none fails), so the first round is the verdict."""
    seen = []

    def solve(base, config, inp, state, **kw):
        seen.append(config)
        n = _vintages(gensets)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            n.optimize(
                solver_name="highs",
                multi_investment_periods=True,
                extra_functionality=F._wrap_with_firm_power(n, None, config),
            )
        return {
            "status": "ok",
            "condition": "optimal",
            "cost_eur": float(n.objective),
            "sizes": {},
            "info": {},
            "network": n,
        }

    monkeypatch.setattr(slr, "forward_checks", lambda result, state, inp: [])
    out = slr.run_sizing(_tiny(), cfg, _inputs(ram_rows=tuple(rows)), solve=solve)
    return out, seen


def test_a_sizing_run_carries_the_ram_k_per_period(monkeypatch):
    cfg = _config()
    out, seen = _vintage_run(monkeypatch, cfg, [_floor(1)])
    assert out["status"] == "converged", out["verdict"]
    assert cfg.firm_power_k is None and all(c.firm_power_k == 1 for c in seen)
    # By hand, k = 1 in each period. 2030: the 2040 module is not active, so a 10 MW genset trips; 30 MW of
    # gensets hold 20 MW + 10 MW, margin 0. 2040: the 30 MW module is the largest unit, so 50 MW is required and
    # one whole module is built (firm 60 MW); the built fleet's largest unit is that module (30 MW, nothing
    # forced by unbuilt candidates), margin 60 - 30 - 20 = 10 MW.
    assert out["firm_power"] == {
        "ram": {
            "run": "ram.json#r1",
            "source": SRC,
            "ram_k": 1,
            "existing_k": None,
            "firm_power_k": 1,
            "kept_existing": False,
            "note": None,
        },
        "periods": {
            "2030": {
                "k": 1,
                "loss_assumed_mw": 10.0,
                "loss_built_mw": 10.0,
                "forced_by_unbuilt_mw": 0.0,
                "solved_firm_mw": 30.0,
                "margin_after_trip_mw": 0.0,
            },
            "2040": {
                "k": 1,
                "loss_assumed_mw": 30.0,
                "loss_built_mw": 30.0,
                "forced_by_unbuilt_mw": 0.0,
                "solved_firm_mw": 60.0,
                "margin_after_trip_mw": 10.0,
            },
        },
    }


def test_a_higher_project_k_is_kept_per_period(monkeypatch):
    out, seen = _vintage_run(
        monkeypatch, _config(firm_power_k=2), [_floor(1)], gensets=4
    )
    assert all(c.firm_power_k == 2 for c in seen)
    assert out["firm_power"]["ram"]["kept_existing"] is True
    assert {P: per["k"] for P, per in out["firm_power"]["periods"].items()} == {
        "2030": 2,
        "2040": 2,
    }


def test_without_ram_rows_or_the_rule_the_result_has_no_firm_power(monkeypatch):
    out, seen = _vintage_run(monkeypatch, _config(), [])
    assert out["firm_power"] is None and all(not F.enabled(c) for c in seen)


_RAM = {"run": "ram.json#r1", "ram_k": 1, "firm_power_k": 1}


@pytest.mark.parametrize(
    "n, reason",
    [
        (None, "no round solved, so no firm-power facts were read"),
        (
            types.SimpleNamespace(),
            "the verdict round's solve kept no solver meta, so no firm-power facts were read",
        ),
        (
            types.SimpleNamespace(meta={}),
            "the firm-power rule was off in the verdict round, so no firm-power facts were read",
        ),
    ],
    ids=["no-round", "no-meta", "rule-off"],
)
def test_a_ram_row_without_facts_says_why_by_name(n, reason):
    """GK A (61) nit on #2904 (applying GK A (60) 5): with a RAM row in play and no facts read,
    `periods` is None beside a named reason, never a bare None that reads as "rule off"."""
    assert slr.firm_power_facts(n, _RAM) == {
        "ram": _RAM,
        "periods": None,
        "periods_reason": reason,
    }


def test_neither_a_ram_row_nor_facts_is_no_firm_power():
    assert slr.firm_power_facts(None, None) is None
    assert slr.firm_power_facts(types.SimpleNamespace(meta={}), None) is None


def test_the_verdict_rounds_network_is_the_one_read(monkeypatch):
    """Two rounds: the first solve's facts are not the result's."""
    calls = []
    rule = {"n": 0}

    def forward(result, state, inp):
        rule["n"] += 1
        return (
            []
            if rule["n"] > 1
            else [slr._check("pst", False, cut={"pst_rhs_mva": 10.0})]
        )

    def solve(base, config, inp, state, **kw):
        n = _vintages()
        if not calls:
            n.loads.at["it", "p_set"] = 10.0  # round one: a lower peak, other facts
        calls.append(1)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            n.optimize(
                solver_name="highs",
                multi_investment_periods=True,
                extra_functionality=F._wrap_with_firm_power(n, None, config),
            )
        return {
            "status": "ok",
            "condition": "optimal",
            "cost_eur": float(n.objective),
            "sizes": {},
            "info": {},
            "network": n,
        }

    monkeypatch.setattr(slr, "forward_checks", forward)
    out = slr.run_sizing(
        _tiny(), _config(), _inputs(ram_rows=(_floor(1),)), solve=solve
    )
    assert len(calls) == 2
    # Round one (10 MW peak) would read a 10 MW margin in 2030; the verdict round's are the one-round run's.
    assert out["firm_power"]["periods"] == {
        "2030": {
            "k": 1,
            "loss_assumed_mw": 10.0,
            "loss_built_mw": 10.0,
            "forced_by_unbuilt_mw": 0.0,
            "solved_firm_mw": 30.0,
            "margin_after_trip_mw": 0.0,
        },
        "2040": {
            "k": 1,
            "loss_assumed_mw": 30.0,
            "loss_built_mw": 30.0,
            "forced_by_unbuilt_mw": 0.0,
            "solved_firm_mw": 60.0,
            "margin_after_trip_mw": 10.0,
        },
    }


# ── the real solve: k reaches the inner LP's firm-power row ───────────────────────────────────────


def test_the_inner_solve_adds_the_firm_power_row_with_the_ram_k():
    cfg = _config(firm_power_unit_mw={"genset": 20.0}, firm_power_bess_duration_h=1.0)
    out = slr.run_sizing(_tiny(), cfg, _inputs(ram_rows=(_floor(1),)))
    assert out["status"] in ("converged", "not_converged"), out["verdict"]
    assert out["firm_power"]["ram"]["firm_power_k"] == 1
    assert (
        list(out["firm_power"]["periods"]) == ["ALL"]
        and out["firm_power"]["periods"]["ALL"]["k"] == 1
    )


def test_the_inner_solve_without_ram_rows_is_unchanged():
    out = slr.run_sizing(_tiny(), _config(), _inputs())
    assert out["firm_power"] is None


# ── P6: a RAM k on a windowed strategy meets firm_power's own refusal ─────────────────────────────


@pytest.mark.parametrize("mode", ["rolling", "myopic"])
def test_a_ram_k_on_a_windowed_strategy_is_refused_in_firm_powers_words(mode):
    cfg = _config(solve_strategy=mode, firm_power_unit_mw={"genset": 20.0})
    out = slr.run_sizing(_tiny(), cfg, _inputs(ram_rows=(_floor(1),)))
    assert out["status"] != "converged"
    words = f"FirmPowerRefusal: firm power is not supported with the '{mode}' solve strategy"
    assert any(words in str(r.get("condition", "")) for r in out["rounds"]), out[
        "rounds"
    ]


# ── P4: the comparison's input digest sees the RAM rows ───────────────────────────────────────────


def _digest(inputs):
    from routers.compare import _fingerprint_request, _used_values
    from services.compare import chosen_sheet

    used = _used_values({"link": "trafo"}, {"xr": 4.0, **inputs})
    req = _fingerprint_request({"intents": [], "critical_mw": 80.0}, used)
    return chosen_sheet.fingerprint(network_sha256=None, grid_code=None, request=req)[
        "inputs_sha256"
    ]


def test_the_comparison_digest_moves_with_the_ram_k_only():
    plain = _digest({})
    assert _digest({"ram_rows": []}) == plain  # no rows: the digest keeps its bytes
    one, two = _digest({"ram_rows": [_floor(1)]}), _digest({"ram_rows": [_floor(2)]})
    assert len({plain, one, two}) == 3


def test_the_runner_leaves_the_callers_config_untouched(monkeypatch):
    cfg = _config()
    before = dataclasses.asdict(cfg)
    _vintage_run(monkeypatch, cfg, [_floor(1)])
    assert dataclasses.asdict(cfg) == before


def test_the_comparison_refuses_ram_rows_sent_with_the_request(client, api_project):
    """Issue 17 R3: RAM rows apply only from a fresh RAM record; the comparison does not read one yet."""
    from tests.test_intent_comparison_endpoint import INPUTS, URL

    body = {
        "intents": [{"intent": "A"}, {"intent": "B"}],
        "critical_mw": 80.0,
        "inputs": {**INPUTS, "ram_rows": [_floor(1)]},
    }
    r = client.post(URL.format(api_project()), json=body)
    assert r.status_code == 422 and r.json()["detail"].startswith("RAM rows: ")
