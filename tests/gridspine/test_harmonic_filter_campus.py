"""
The harmonic filter design of a campus run (DC template review 08): the
four CSVs, the candidate buses and the chosen set in the reactive balance.
"""

import json

import pandas as pd
import pytest
import yaml

from gridspine.drivers.campus_study import (
    BALANCE_COLUMNS,
    BALANCE_NOT_SIZED,
    CAMPUS_YAML,
    HARMONIC_FILTER_BRANCHES_CSV,
    HARMONIC_FILTER_CSV,
    HARMONIC_FILTER_ENVELOPE_CSV,
    HARMONIC_FILTER_SCAN_CSV,
    harmonic_filter_campus,
    harmonic_filter_with_basis,
    load_run_campus,
    rank_campus,
)
from gridspine.schema.contracts import ContractError
from gridspine.static import harmonic_filter as hf
from gridspine.static.campus_reactive import ReactiveRequirement, reactive_need
from tests.gridspine.test_harmonics_campus import _hub
from tests.gridspine.test_harmonics_campus import _run as _run_as_drafted

#: ``reactive_need(...).q0_mvar`` of the fixture's first hour on master (before ``fixed_shunts``).
PLAIN_Q0 = 15.273229190991174


def _run(tmp_path, n, edit=None):
    """A run whose campus file states its highest and its lowest fault level (the same)."""

    def stated(spec):
        for end in ("sk_max_mva", "sk_min_mva"):
            spec["campus"]["pcc"][end]["source"] = "datasheet"
        if edit:
            edit(spec)

    return _run_as_drafted(tmp_path, n, stated)


def test_the_projects_one_fault_level_is_the_highest_and_the_lowest_is_asked_for(
    tmp_path,
):
    # the draft takes the project's one level as the highest and assumes the same for the lowest
    run, _ = _run_as_drafted(tmp_path / "a", _hub(rated=(6.0, 2.0)))
    d = harmonic_filter_campus(run)
    assert d.chosen is None and not {"chosen", "pass"} & set(d.rows["verdict"])
    # a fail at the level that is known stays one
    assert "reject" in set(d.rows["verdict"])
    assert set(d.rows["sk_max_mva"]) == {2000.0}
    assert d.rows["note"].str.contains(hf.NO_SK_MIN, regex=False).all()
    assert not d.rows["note"].str.contains(hf.NO_SK_MAX, regex=False).any()
    # the same number stated by someone is a lowest level: told by its source, not by being equal
    run, _ = _run(tmp_path / "b", _hub(rated=(6.0, 2.0)))
    d = harmonic_filter_campus(run)
    assert d.chosen is not None and set(d.rows["sk_min_mva"]) == {2000.0}


@pytest.mark.parametrize(
    "highest, lowest, asked",
    [
        ("project", "assumed", [hf.NO_SK_MIN]),
        # a file drafted before the source marks
        ("assumed", "assumed", [hf.NO_SK_BOTH]),
        ("calculated", "user", [hf.NO_SK_MAX]),
        ("assumed", "datasheet", [hf.NO_SK_MAX]),
        ("measured", "calculated", [hf.NO_SK_MIN]),
        ("user", "user", []),  # a number typed into the campus file
        ("project", "measured", []),
        ("measured", "datasheet", []),
        ("datasheet", "project", []),
    ],
)
def test_each_end_nobody_stated_is_asked_for_by_name(tmp_path, highest, lowest, asked):
    def edit(spec):
        for end, source in (("sk_max_mva", highest), ("sk_min_mva", lowest)):
            spec["campus"]["pcc"][end]["source"] = source

    run, _ = _run_as_drafted(tmp_path, _hub(sk=1e5, rated=(1.0, 1.0)), edit)
    row = harmonic_filter_campus(run).rows.iloc[0]
    texts = (hf.NO_SK_MAX, hf.NO_SK_MIN, hf.NO_SK_BOTH)
    assert [t for t in texts if t in row["note"]] == asked
    assert row["verdict"] == (hf.NOT_EVALUATED if asked else hf.NO_FILTER_NEEDED), row[
        "note"
    ]


def test_a_typical_minimum_clears_nothing_until_someone_states_it(tmp_path):
    def stated(also_minimum):
        def edit(spec):
            pcc = spec["campus"]["pcc"]
            pcc["sk_max_mva"] = {"value": 90000.0, "source": "datasheet"}
            if also_minimum:
                pcc["sk_min_mva"]["source"] = "measured"

        return edit

    def row(name, also_minimum):
        n = _hub(rated=(0.01, 0.01))
        n.buses = n.buses.drop(columns="eh_sk_mva")
        run, _ = _run_as_drafted(tmp_path / name, n, stated(also_minimum))
        return harmonic_filter_campus(run).rows.iloc[0]

    typical = row("a", False)
    assert typical["verdict"] == hf.NOT_EVALUATED
    assert hf.NO_SK_MIN in typical["note"]
    # the same number, stated: the text above can be acted on
    known = row("b", True)
    assert hf.NO_SK_MIN not in known["note"]
    assert known["verdict"] == hf.NO_FILTER_NEEDED, known["note"]


def test_the_run_writes_the_design_and_chooses_a_bank(tmp_path):
    run, _ = _run(tmp_path, _hub(rated=(6.0, 2.0)))
    d = harmonic_filter_campus(run)
    rows = pd.read_csv(run / HARMONIC_FILTER_CSV)
    assert list(rows.columns) == [*hf.COLUMNS, *BALANCE_COLUMNS] and len(rows) == len(
        d.rows
    )
    assert set(rows["bus"]) == {"GRID", "MV"}  # the PCC and the compensation bus
    chosen = rows[rows["verdict"] == "chosen"]
    assert len(chosen) == 1
    c = chosen.iloc[0]
    assert c["tdd_before_pct"] > c["tdd_limit_pct"] >= c["tdd_pct"]
    assert c["balance_note"] == BALANCE_NOT_SIZED and pd.isna(c["q_cap_with_mvar"])
    assert (rows.loc[rows["verdict"] != "chosen", "balance_note"]).isna().all()
    branches = pd.read_csv(run / HARMONIC_FILTER_BRANCHES_CSV)
    assert list(branches.columns) == list(hf.BRANCH_COLUMNS) and set(
        branches["candidate"]
    ) == set(rows["candidate"])
    scan = pd.read_csv(run / HARMONIC_FILTER_SCAN_CSV)
    assert list(scan.columns) == list(hf.SCAN_COLUMNS)
    n_max = int(rows["branches"].max())
    assert set(scan["corner"]) == {
        lb for n in range(1, n_max + 1) for _, _, lb in hf.branch_corners(n)
    }
    env = pd.read_csv(run / HARMONIC_FILTER_ENVELOPE_CSV)
    assert list(env["h"]) == list(range(1, 51))


def test_a_passing_campus_writes_one_status_row(tmp_path):
    run, _ = _run(tmp_path, _hub(sk=1e5, rated=(1.0, 1.0)))
    harmonic_filter_campus(run)
    rows = pd.read_csv(run / HARMONIC_FILTER_CSV)
    assert list(rows["verdict"]) == [hf.NO_FILTER_NEEDED]
    for name in (
        HARMONIC_FILTER_BRANCHES_CSV,
        HARMONIC_FILTER_SCAN_CSV,
        HARMONIC_FILTER_ENVELOPE_CSV,
    ):
        assert pd.read_csv(run / name).empty


def test_the_chosen_mvar_enters_the_reactive_balance_of_the_sized_hours(tmp_path):
    run, _ = _run(tmp_path, _hub(rated=(6.0, 2.0)))
    rank_campus(run, k=1)
    c = harmonic_filter_campus(run).rows.set_index("verdict").loc["chosen"]
    assert c["balance_note"].startswith("residual compensation over")
    assert "hours_left_out" not in c
    # an always-in capacitor shifts the need toward inductive: never more capacitive, never less inductive
    assert 0.0 <= c["q_cap_with_mvar"] <= c["q_cap_without_mvar"]
    assert c["q_ind_with_mvar"] <= c["q_ind_without_mvar"] <= 0.0


def test_a_fixed_shunt_is_counted_and_none_changes_nothing(tmp_path):
    from gridspine.drivers.campus_study import campus_tables

    run, _ = _run(tmp_path, _hub(rated=(6.0, 2.0)))
    path = run / CAMPUS_YAML  # PLAIN_Q0 is at the load power factor drafts had then
    spec = yaml.safe_load(path.read_text())
    for unit in spec["campus"]["units"].values():
        if unit["kind"] == "load":
            unit["pf"]["value"] = 0.98
    path.write_text(yaml.safe_dump(spec, sort_keys=False))
    campus = load_run_campus(run)
    hourly, _ = campus_tables(run)
    rows = hourly[
        (hourly["period"] == hourly["period"].iloc[0])
        & (hourly["hour"] == hourly["hour"].iloc[0])
    ]
    req = ReactiveRequirement(q_limit_mvar=1e6, clause="test", source="assumed")
    plain = reactive_need(campus, rows, req)
    same = reactive_need(campus, rows, req, fixed_shunts=())
    assert same == plain and plain.compliant_without
    assert plain.q0_mvar == pytest.approx(
        PLAIN_Q0, rel=1e-6
    )  # master's value on this fixture
    five = reactive_need(campus, rows, req, fixed_shunts=(("MV", 5.0),))
    # 5 Mvar at 1 pu less the transformer's change in losses: the PCC imports about 5 Mvar less
    assert plain.q0_mvar - five.q0_mvar == pytest.approx(5.0, rel=0.1)
    with pytest.raises(ContractError, match="unknown bus 'nowhere'"):
        reactive_need(campus, rows, req, fixed_shunts=(("nowhere", 5.0),))


# --- mutant kills (GK A H4) on the driver -----------------------------------


def test_no_transformer_in_service_gives_no_impedance():
    import pandapower as pp

    from gridspine.drivers.campus_study import _trafo_z

    net = pp.create_empty_network()
    hv, lv = pp.create_bus(net, vn_kv=132.0), pp.create_bus(net, vn_kv=33.0)
    assert _trafo_z(net, hv, lv) is None


def test_a_missing_compensation_bus_is_refused(tmp_path, monkeypatch):
    import gridspine.static.campus_reactive as cr

    run, _ = _run(tmp_path, _hub(rated=(6.0, 2.0)))
    monkeypatch.setattr(cr, "compensation_bus", lambda campus: "nowhere")
    with pytest.raises(ContractError, match="'nowhere' is not in the campus network"):
        harmonic_filter_campus(str(run))


def test_a_code_clearance_adds_no_note_and_no_converged_hour_leaves_no_balance(
    tmp_path, monkeypatch
):
    import dataclasses

    import gridspine.drivers.campus_study as cs
    import gridspine.static.harmonic_scan as hs

    run, _ = _run(tmp_path, _hub(rated=(6.0, 2.0)))
    rank_campus(run, k=1)
    monkeypatch.setattr(
        hs, "clearance_from_profile", lambda code: (0.5, [{"source": "code"}])
    )
    real = cs.reactive_need
    monkeypatch.setattr(
        cs,
        "reactive_need",
        lambda *a, **k: dataclasses.replace(real(*a, **k), converged=False),
    )
    d = harmonic_filter_campus(str(run))
    c = d.rows.set_index("verdict").loc["chosen"]
    assert c["balance_note"].startswith("reactive balance not evaluated")
    assert c["hours_left_out"] == c["hours_sized"] > 0
    assert pd.isna(c["q_cap_with_mvar"])
    assert not d.envelope["note"].astype(str).str.contains("not the grid code").any()


def test_the_transformer_impedance_by_hand():
    # 50 MVA, vk 12 %, vkr 0.5 %, 33 kV side: base 33^2 / 50 = 21.78 ohm, Z 2.6136, R 0.1089,
    # X = sqrt(Z^2 - R^2); two in parallel halve it, one out of service is left out
    import math

    import pandapower as pp

    from gridspine.drivers.campus_study import _trafo_z

    net = pp.create_empty_network()
    hv, lv = pp.create_bus(net, vn_kv=132.0), pp.create_bus(net, vn_kv=33.0)
    kw = dict(sn_mva=50.0, vn_hv_kv=132.0, vn_lv_kv=33.0, vkr_percent=0.5)
    kw |= dict(vk_percent=12.0, pfe_kw=0.0, i0_percent=0.0)
    pp.create_transformer_from_parameters(net, hv, lv, **kw)
    r, x = _trafo_z(net, hv, lv)
    assert r == pytest.approx(0.1089, rel=1e-12)
    assert x == pytest.approx(math.sqrt(2.6136**2 - 0.1089**2), rel=1e-12)
    pp.create_transformer_from_parameters(net, hv, lv, **kw)
    pp.create_transformer_from_parameters(net, hv, lv, in_service=False, **kw)
    assert _trafo_z(net, hv, lv) == pytest.approx((r / 2, x / 2), rel=1e-12)


# ── DC review 08 PR2 (GK A W6): the freshness basis records each effective input ──


def test_each_effective_input_changes_its_own_basis_key(monkeypatch):
    import copy
    import importlib.util
    from pathlib import Path

    from gridspine.drivers import campus_study as cs
    from gridspine.static import harmonic_filter as hf
    from gridspine.static import harmonic_scan as hs
    from gridspine.static import harmonics as hm

    spec_ = importlib.util.spec_from_file_location(
        "thf", Path(__file__).with_name("test_harmonic_filter.py")
    )
    thf = importlib.util.module_from_spec(spec_)
    spec_.loader.exec_module(thf)
    site = thf._site(spectrum="5: 20, 7: 14")
    spec = {"campus": {"pcc": {"bus": "PoC", "vn_kv": 33.0}}}
    band = {"q_min_mvar": -5.0, "q_max_mvar": 5.0}
    base = cs._filter_basis(site, spec, band)
    # A stored basis read back from JSON compares equal (NaN cells, numpy types, tuples).
    assert json.loads(json.dumps(base)) == base == cs._filter_basis(site, spec, band)

    def changed(**over):
        s = copy.deepcopy(site)
        sp, qb = over.pop("spec", spec), over.pop("q_band", band)
        for k, v in over.items():
            setattr(s, k, v)
        new = cs._filter_basis(s, sp, qb)
        return {k for k in base if json.dumps(base[k]) != json.dumps(new[k])}

    units = site.units.copy()
    units.loc[0, "harmonic_spectrum"] = "5: 21, 7: 14"
    net = copy.deepcopy(site.net)
    net.f_hz = 50.0
    cases = {**site.cases, "min": (400.0, 0.1)}
    for over, key in (
        ({"poc": "PCC"}, "poc"),
        ({"sk_mva": 400.0}, "sk_mva"),
        ({"i_l_mva": 30.0}, "i_l_mva"),
        ({"vn_kv": 20.0}, "vn_kv"),
        ({"standard": "ieee519-2022"}, "standard"),
        ({"law": "arithmetic"}, "law"),
        ({"units": units}, "units"),
        ({"background_pct": {5: 1.0}}, "background_pct"),
        ({"net": net}, "f_hz"),
        ({"cases": cases}, "cases"),
        ({"limit_h": 0.3}, "limit_h"),
        ({"limit_assumed": True}, "limit_assumed"),
        ({"buses": [*site.buses, ("MV", 1, 11.0, (0.1, 1.0))]}, "buses"),
        ({"spec": {"campus": {"pcc": {"bus": "PoC", "vn_kv": 20.0}}}}, "campus_spec"),
        ({"generation": ({"component": "Generator", "unit": "g"},)}, "generation"),
        ({"sk_max_mva": 900.0}, "sk_max_mva"),
        ({"sk_min_stated": False}, "sk_min_stated"),
        ({"limits": hm.Limits(thd_pct=50.0, orders_pct={5: 2.0})}, "limits"),
        ({"q_band": {**band, "q_max_mvar": 6.0}}, "q_band"),
    ):
        assert changed(**over) == {key}, key
    # A NaN, an infinity and a missing value are three different values.
    assert (
        len({json.dumps(cs._plain_json(v)) for v in (float("nan"), float("inf"), None)})
        == 3
    )
    for module, name, key in (
        (hf, "DETUNE", "settings"),
        (hf, "Q_SINGLE", "settings"),
        (hf, "MVAR_STEPS", "settings"),
        (hf, "CORNERS", "settings"),
        (hs, "DH", "screens"),
    ):
        with monkeypatch.context() as mp:
            value = getattr(module, name)
            mp.setattr(
                module, name, value * 2 if not isinstance(value, tuple) else value[:-1]
            )
            assert changed() == {key}, name
    assert set(base) == {
        "poc",
        "sk_mva",
        "sk_max_mva",
        "sk_min_stated",
        "limits",
        "i_l_mva",
        "vn_kv",
        "standard",
        "law",
        "units",
        "generation",
        "background_pct",
        "campus_spec",
        "cases",
        "f_hz",
        "limit_h",
        "limit_assumed",
        "buses",
        "q_band",
        "settings",
        "screens",
    }


def test_a_staging_directory_takes_the_tables_and_the_run_keeps_none(tmp_path):
    run, _ = _run(tmp_path, _hub(rated=(6.0, 2.0)))
    staged = tmp_path / "staged"
    staged.mkdir()
    design, basis = harmonic_filter_with_basis(str(run), out_dir=staged)
    assert design.chosen is not None and basis["poc"]
    for name in (
        HARMONIC_FILTER_CSV,
        HARMONIC_FILTER_BRANCHES_CSV,
        HARMONIC_FILTER_SCAN_CSV,
        HARMONIC_FILTER_ENVELOPE_CSV,
    ):
        assert (staged / name).is_file() and not (run / name).exists()


def test_a_genset_sets_the_strictest_row_of_the_campus_and_a_ups_does_not(tmp_path):
    from gridspine.drivers.campus_study import tdd_campus

    def rows(name, genset):
        n = _hub()
        n.remove("Generator", "pv")
        if genset:
            n.add("Generator", "genset", bus="mv", carrier="diesel", p_nom=5.0)
            n.generators_t.p["genset"] = 0.0

        def assumed(value):
            return {"value": value, "source": "assumed"}

        def as_ups(spec):
            units = spec["campus"]["units"]
            load = next(k for k, u in units.items() if u["pypsa_name"] == "dc_load")
            unit = next(u for u in units.values() if u["pypsa_name"] == "bess")
            unit["kind"] = "ups"
            del unit["k_sc"], unit["rx_sc"]  # a UPS feeds no fault
            unit["island"] = {
                "it_load": [load],
                "walk_in_s": assumed(15.0),
                "f_window_hz": assumed(2.0),
            }

        run, _ = _run(tmp_path / name, n, as_ups)
        return tdd_campus(run).iloc[0], harmonic_filter_campus(run).rows.iloc[0]

    tdd, filt = rows("ups", False)
    assert list(tdd["generation_units"]) == [] and tdd["band"] == tdd["own_row_band"]
    strict_tdd, strict_filt = rows("genset", True)
    assert list(strict_tdd["generation_units"]) == ["Generator genset"]
    assert strict_tdd["band"] != strict_tdd["own_row_band"] == tdd["band"]
    # the filter is judged on the same row as the screen
    assert filt["tdd_limit_pct"] == tdd["tdd_limit_pct"]
    assert strict_filt["tdd_limit_pct"] == strict_tdd["tdd_limit_pct"]
    assert strict_filt["tdd_limit_pct"] < filt["tdd_limit_pct"]
