"""DC study chain 42: the committable simple-cycle gas turbine candidate in the defaults pack and both DC
templates (owner decision DC-CHAIN-SCGT), on issue 02's committable-unit machinery."""

from __future__ import annotations

import csv
import json
import queue

import pandas as pd
import pytest

from project_templates import eh_templates as T
from services import fuel_curve
from services.library.defaults_pack.loader import VERSIONS_DIR, load_defaults_pack
from services.solver import committable_ramp as R
from services.solver import process_uc as U
from services.solver_service import SolverConfig, build_lp_chain

NEW, PREV = VERSIONS_DIR / "2026-12-04", VERSIONS_DIR / "2026-12-03"
XLSX = "https://raw.githubusercontent.com/PyPSA/technology-data/refs/tags/v0.14.0/inputs/technology_data_for_el_and_dh.xlsx"
SHEET = "sheet '52 OCGT - Natural gas'"


def _on(tid, **extra):
    from models.flex_archetypes import DataCentreLoadSpec

    spec = {**T.dc_load_preset(tid), "scgt_candidate": True, **extra}
    return T.BUILDERS[tid](load_spec=DataCentreLoadSpec.model_validate(spec))


def _run_sim(n):
    import threading

    from services.pypsa_service import PyPSAService
    from services.solver_service import run_simulation

    PyPSAService.set_network(n)
    status, cond = run_simulation(
        SolverConfig(),
        n,
        PyPSAService.get_lock(),
        threading.Event(),
        queue.SimpleQueue(),
        state_update=lambda **kw: None,
    )
    assert status in ("ok", "optimal"), cond
    return n


# ── the pack ───────────────────────────────────────────────────────────────


def test_pack_2026_12_04_is_2026_12_03_plus_the_scgt_rows():
    new = (NEW / "values.csv").read_bytes().splitlines()
    prev = (PREV / "values.csv").read_bytes().splitlines()
    assert new[: len(prev)] == prev
    added = new[len(prev) :]
    assert len(added) == 11 and all(r.startswith(b"scgt.investment.") for r in added)
    for name in ("finance.yaml", "tariffs.json"):
        assert (NEW / name).read_bytes() == (PREV / name).read_bytes(), name
    for p in (PREV / "load_profiles").iterdir():
        assert (NEW / "load_profiles" / p.name).read_bytes() == p.read_bytes(), p.name
    assert sorted(p.name for p in (NEW / "load_profiles").iterdir()) == sorted(
        p.name for p in (PREV / "load_profiles").iterdir()
    )
    new_m, prev_m = (json.loads((d / "manifest.json").read_text()) for d in (NEW, PREV))
    keep = ("version", "seeded_from", "scgt_technology")
    assert {k: v for k, v in new_m.items() if k not in keep} == {
        k: v for k, v in prev_m.items() if k not in ("version", "seeded_from")
    }


def _rows():
    with (NEW / "values.csv").open() as f:
        return {
            r["key"].split(".")[-1]: r
            for r in csv.DictReader(f)
            if r["technology"] == "scgt"
        }


def test_every_new_row_has_a_source_and_its_year():
    """Every row names its source and the year it was taken (source_year); a sourced row also the
    projection year it reads; a money row its currency and money year."""
    rows = _rows()
    assert set(rows) == {
        "overnight",
        "fom_share",
        "lifetime",
        "efficiency",
        "vom",
        "min_load",
        "efficiency_min_load",
        "start_time_warm",
        "start_time_cold",
        "ramp",
        "start_cost",
    }
    for param, r in rows.items():
        assert r["source"] and r["source_year"] == "2026", param
        if r["source_url"]:
            assert r["projection_year"] == "2030", param
        else:
            assert r["source"].startswith("assumed") and r["illustrative"] == "true", (
                param
            )
    for param in ("overnight", "vom", "start_cost"):
        assert (rows[param]["currency"], rows[param]["money_year"]) == (
            "EUR",
            "2025",
        ), param


def test_pack_rows_carry_the_dea_sheet_52_values():
    pack = load_defaults_pack("2026-12-04")

    def v(p):
        return pack.value(f"scgt.investment.{p}").value

    # technology-data v0.14.0 costs_2030 OCGT (2025 EUR)
    assert v("overnight") == pytest.approx(581394.9)
    assert v("efficiency") == pytest.approx(0.41) and v("vom") == pytest.approx(6.0111)
    # DEA sheet 52, 2030 column
    assert v("min_load") == pytest.approx(0.20)
    assert v("start_time_warm") == pytest.approx(5 / 60) and v(
        "start_time_cold"
    ) == pytest.approx(10 / 60)
    assert v("ramp") == pytest.approx(0.30)
    # 43 EUR/MW/start (2015 EUR) x technology-data's factor for the sheet (0.43524 MEUR/MW -> 581.3949 EUR/kW)
    assert v("start_cost") == pytest.approx(43 * 581.3949 / 435.24, abs=1e-4)
    assert v("efficiency_min_load") == pytest.approx(0.35)
    rows = _rows()
    for p in ("min_load", "start_time_warm", "start_time_cold", "ramp", "start_cost"):
        assert SHEET in rows[p]["source"] and rows[p]["source_url"] == XLSX, p
        assert rows[p]["range_source"] == (
            "assumed" if p == "start_cost" else "source"
        ), p


# ── the candidate in the templates ─────────────────────────────────────────


def test_the_candidate_is_committable_modular_and_extendable_with_its_limits():
    n = _on("eh_datacenter")
    g = n.generators.loc["scgt_new"]
    assert bool(g.committable) and bool(g.p_nom_extendable)
    assert g.p_nom_mod == g.p_nom_max == T.SCGT_UNIT_MW == 20.0
    assert g.p_min_pu == pytest.approx(0.20)
    assert g.start_up_cost == pytest.approx(T._scgt_row("start_cost") * 20.0)
    assert g.up_time_before == 0
    assert g.overnight_cost == pytest.approx(581394.9)
    # 30 %/min over a 1 h snapshot caps at 1; the start hour runs 55 of 60 min (a 5 min warm start).
    assert g.ramp_limit_up == g.ramp_limit_down == 1.0
    assert g.ramp_limit_start_up == pytest.approx(1 - 5 / 60)
    assert g.ramp_limit_start_up >= g.p_min_pu  # a start is always feasible
    assert pd.isna(g.ramp_limit_shut_down)
    # The per-minute ramp and the start time ride along, so the solve derives the limits from its snapshots.
    assert g[R.RATE] == pytest.approx(0.30) and g[R.START_H] == pytest.approx(5 / 60)
    staged = _on("eh_datacenter_staged")
    assert sorted(x for x in staged.generators.index if x.startswith("scgt")) == [
        "scgt_new_2027",
        "scgt_new_2030",
        "scgt_new_2035",
    ]
    assert "scgt_new" not in staged.generators.index


def test_the_start_up_ramp_is_at_least_the_minimum_load(monkeypatch):
    """A start time longer than (1 − minimum load) of the snapshot is floored at the minimum load."""
    rows = {"ramp": 0.3, "min_load": 0.2, "start_time_warm": 0.95}
    monkeypatch.setattr(T, "_scgt_row", lambda p: rows[p])
    assert T.scgt_ramp() == (1.0, 0.2)
    rows.update(ramp=0.01, start_time_warm=0.5)
    assert T.scgt_ramp() == (pytest.approx(0.6), 0.5)


@pytest.mark.parametrize("tid", ["eh_datacenter", "eh_datacenter_staged"])
def test_linearised_uc_with_only_the_scgt_on_names_the_scgt(tid):
    # GK A ask 3 on #2372: the refusal names the candidate that is on, not the CCGT.
    n = _on(tid)
    with pytest.raises(U.LinearisedModularRefusal, match="Generator:scgt_new") as e:
        U.refuse_linearised_modular(n, {"linearized_unit_commitment": True})
    msg = str(e.value)
    assert "turn the simple-cycle gas turbine (SCGT) candidate off" in msg
    assert "CCGT" not in msg


def test_linearised_uc_with_both_candidates_on_names_both():
    n = _on("eh_datacenter", ccgt_candidate=True)
    with pytest.raises(U.LinearisedModularRefusal) as e:
        U.refuse_linearised_modular(n, {"linearized_unit_commitment": True})
    assert (
        "turn the CCGT candidate and the simple-cycle gas turbine (SCGT) candidate off"
        in str(e.value)
    )


def test_the_candidate_is_off_unless_the_toggle_is_true():
    from models.flex_archetypes import DataCentreLoadSpec

    for tid in ("eh_datacenter", "eh_datacenter_staged"):
        raw = dict(T.dc_load_preset(tid))
        assert not any(
            x.startswith("scgt") for x in T.BUILDERS[tid]().generators.index
        ), tid
        for flag in (None, False):
            off = T.BUILDERS[tid](
                load_spec=DataCentreLoadSpec.model_validate(
                    {**raw, "scgt_candidate": flag}
                )
            )
            assert not any(x.startswith("scgt") for x in off.generators.index), (
                tid,
                flag,
            )
        assert any(x.startswith("scgt_new") for x in _on(tid).generators.index), tid
        on_spec = DataCentreLoadSpec.model_validate({**raw, "scgt_candidate": True})
        ledger = T.template_meta(tid, load_spec=on_spec)["ledger"]
        assert {
            r["item"] for r in ledger if str(r.get("entity", "")).startswith("scgt")
        } >= {
            "scgt_ramp",
            "scgt_start_up_ramp",
            "scgt_efficiency_min_load",
            "scgt_heat_rate",
            "scgt_min_load",
            "scgt_start_cost",
        }, tid
        assert not any(
            "scgt" in str(r.get("entity", "")) for r in T.template_meta(tid)["ledger"]
        ), tid
        assert "scgt_candidate" not in DataCentreLoadSpec.model_validate(
            raw
        ).model_dump(mode="json")
        # Both candidates together: two separate units.
        both = _on(tid, ccgt_candidate=True).generators.index
        assert any(x.startswith("ccgt_new") for x in both) and any(
            x.startswith("scgt_new") for x in both
        )


def test_the_display_names_list_it():
    from services.template_display_names import label_for

    assert (
        label_for("eh_datacenter", "Generator", "scgt_new")
        == "New gas turbine (simple cycle)"
    )
    assert (
        label_for("eh_datacenter_staged", "Generator", "scgt_new_2030")
        == "New gas turbine (simple cycle) (2030)"
    )


def test_two_segment_heat_rate_follows_both_efficiencies():
    no_load, slope = T.scgt_heat_rate()
    assert no_load + slope == pytest.approx(1 / 0.41)  # full load
    assert no_load + slope * 0.20 == pytest.approx(0.20 / 0.35)  # minimum stable load
    g = _on("eh_datacenter").generators.loc["scgt_new"]
    assert g[fuel_curve.SLOPE] == pytest.approx(slope) and g[
        fuel_curve.NO_LOAD
    ] == pytest.approx(no_load)
    # The slope's gas plus the pack's variable O&M.
    assert g.marginal_cost == pytest.approx(slope * T.ccgt_fuel_price() + 6.0111)
    assert g.stand_by_cost == pytest.approx(no_load * 20.0 * T.ccgt_fuel_price())


def test_min_load_start_ramp_and_heat_rate_reach_the_lp():
    """The built network's LP: our ramp rows for the unit with its status and the start-up ramp, PyPSA's cells
    masked, the minimum-load row, and the fuel curve's no-load cost on the status."""
    n = _on("eh_datacenter")
    fn = build_lp_chain(n, SolverConfig(), queue.SimpleQueue())
    n.optimize.create_model(include_objective_constant=False)
    fn(n, n.snapshots)
    m = n.model
    assert (m.constraints[R.UP].labels.sel(name="scgt_new") == -1).all()
    t = n.snapshots[5]
    row = m.constraints[R.OWN_UP].sel(snapshot=t, name="scgt_new")
    terms = {}
    for v, k in zip(row.vars.values.ravel(), row.coeffs.values.ravel()):
        if v >= 0:
            name, pos = m.variables.get_label_position(int(v))
            key = (name, pos["snapshot"] == t)
            terms[key] = terms.get(key, 0.0) + float(k)
    rsu = 1 - 5 / 60
    # RU·P for a unit kept on (E1-32: this hour's status, not the hour before), RSU·P for one started
    assert terms[("Generator-status", True)] == pytest.approx(-20.0)
    assert ("Generator-status", False) not in terms
    assert terms[("Generator-start_up", True)] == pytest.approx((1.0 - rsu) * 20.0)
    lo = m.constraints["Generator-com-mod-p-lower"].sel(snapshot=t, name="scgt_new")
    assert -0.20 * 20.0 in [pytest.approx(float(k)) for k in lo.coeffs.values.ravel()]
    obj = m.objective.expression
    status = (
        m.variables["Generator-status"].sel(snapshot=t, name="scgt_new").labels.item()
    )
    coeff = float(obj.coeffs.values[obj.vars.values == status].sum())
    no_load = T.scgt_heat_rate()[0]
    assert coeff == pytest.approx(
        no_load
        * 20.0
        * T.ccgt_fuel_price()
        * float(n.snapshot_weightings.objective.loc[t])
    )


def test_a_plan_with_the_candidate_commits_and_ramps_within_its_limits():
    """Cheap gas: the template builds the module, commits it and every hour respects the minimum load, the
    start-up ramp and the ramp rows; a start is priced at the week's weight."""
    n = _on("eh_datacenter")
    n.generators.at["scgt_new", fuel_curve.PRICE] = 5.0
    _run_sim(n)
    assert n.generators.at["scgt_new", "p_nom_opt"] == pytest.approx(20.0, abs=1e-6)
    p = n.generators_t.p["scgt_new"]
    s = n.generators_t.status["scgt_new"].round()
    assert (p[s > 0] >= 0.20 * 20.0 - 1e-6).all() and (p[s == 0] <= 1e-6).all()
    assert (s > 0).any()
    ru, rsu = T.scgt_ramp()
    pp, sp = p.shift(1).fillna(0.0), s.shift(1).fillna(0.0)
    assert ((p - pp) <= ru * 20.0 * sp + rsu * 20.0 * (s - sp) + 1e-6).all()
    assert ((p - pp) >= -ru * 20.0 * s - 1.0 * 20.0 * (sp - s) - 1e-6).all()
    starts = n.generators_t.start_up["scgt_new"]
    assert (
        round(float(starts.sum())) == 1
    )  # off before the horizon (up_time_before = 0): one start
    # The start-up row binds: the start hour runs at 0.9167 x 20 MW, not at full output.
    assert p[starts.round() > 0].tolist() == pytest.approx([rsu * 20.0])
    assert U.priced_start_cost(
        n, "Generator", "scgt_new", "start_up_cost", starts
    ) == pytest.approx(
        T._scgt_row("start_cost") * 20.0 * T.WEIGHT * float(starts.sum())
    )


def test_the_staged_plan_builds_and_ramps_the_candidate_across_periods():
    """Multi-period: each period's unit is active from its build year; every row holds across the period
    boundaries, and a unit whose first active snapshot is a start runs at most the start-up ramp there."""
    n = _on("eh_datacenter_staged")
    units = [x for x in n.generators.index if x.startswith("scgt_new_")]
    n.generators.loc[units, fuel_curve.PRICE] = 5.0
    fuel_curve.apply(n, units, stamp=False)
    _run_sim(n)
    built = n.generators.loc[units, "p_nom_opt"].round(6)
    assert built.max() == pytest.approx(20.0), built.to_dict()
    ru, rsu = T.scgt_ramp()
    for u in built.index[built > 0]:
        p = n.generators_t.p[u]
        s = n.generators_t.status[u].round()
        assert (p[s > 0] >= 0.20 * 20.0 - 1e-6).all() and (p[s == 0] <= 1e-6).all(), u
        pp, sp = p.shift(1).fillna(0.0), s.shift(1).fillna(0.0)
        assert ((p - pp) <= ru * 20.0 * sp + rsu * 20.0 * (s - sp) + 1e-6).all(), u
        assert ((p - pp) >= -ru * 20.0 * s - 20.0 * (sp - s) - 1e-6).all(), u


def test_the_heat_rate_is_convex_and_counts_modules_and_module_starts():
    """GK A G5: fuel = no_load·P·s + slope·p with both terms ≥ 0 (two convex segments); at minimum load a
    module burns p_min·P/η_min, at full load P/η_full, and two modules twice that. A start is priced per
    module started. A start takes 5 minutes, so a module gives 11/12 of its size at most in the hour it starts:
    40 MW need the second one an hour earlier, as with two units of their own (E1-32)."""
    import pypsa

    no_load, slope = T.scgt_heat_rate()
    assert no_load > 0 and slope > 0
    size, m = T.SCGT_UNIT_MW, 0.20
    for s in (1, 2):
        assert no_load * size * s + slope * m * size * s == pytest.approx(
            s * m * size / 0.35
        )
        assert no_load * size * s + slope * size * s == pytest.approx(s * size / 0.41)

    n = pypsa.Network()
    n.set_snapshots(range(4))
    n.add("Carrier", "gas")
    n.add("Bus", "dc_mv", carrier="gas")
    n.add("Load", "l", bus="dc_mv", p_set=[4.0, 20.0, 40.0, 4.0])
    n.add(
        "Generator", "slack", bus="dc_mv", carrier="gas", p_nom=100.0, marginal_cost=1e6
    )  # dearer than a module
    T._add_scgt(n, "gt")
    n.generators.at["gt", "p_nom_max"] = 2 * size
    n.optimize(
        solver_name="highs",
        extra_functionality=R.wrap_lp(n, None),
        solver_options={"output_flag": False},
        include_objective_constant=False,
    )
    p, s = n.generators_t.p["gt"], n.generators_t.status["gt"].round()
    assert s.tolist() == [1.0, 2.0, 2.0, 1.0] and p.tolist() == pytest.approx(
        [4.0, 20.0, 40.0, 4.0]
    )
    fuel = fuel_curve.no_load_fuel_t(n)["gt"] + slope * p
    # 20 MW from two modules: each at 10 MW, 6/16 of the way from its minimum of 4 MW to its 20 MW.
    half = 4 / 0.35 + 6 / 16 * (20 / 0.41 - 4 / 0.35)
    assert fuel.tolist() == pytest.approx([4 / 0.35, 2 * half, 40 / 0.41, 4 / 0.35])
    starts = n.generators_t.start_up["gt"].round()
    assert starts.tolist() == [1.0, 1.0, 0.0, 0.0]  # one module, then the second
    assert U.priced_start_cost(
        n, "Generator", "gt", "start_up_cost", starts
    ) == pytest.approx(2 * T._scgt_row("start_cost") * size)


def test_the_default_builds_carry_no_covered_unit():
    """GK A G7: off by default, so the hook is a no-op and the default LP is master's (the digests are pinned
    by test_dc_ccgt_candidate.test_the_default_build_is_masters_apart_from_the_pack_stamp)."""
    for tid in ("eh_datacenter", "eh_datacenter_staged"):
        assert R.units(T.BUILDERS[tid]()).empty, tid
        assert not R.units(_on(tid)).empty, tid
