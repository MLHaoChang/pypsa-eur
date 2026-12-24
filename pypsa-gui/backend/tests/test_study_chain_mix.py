"""DC chain 21: the candidate mixes (``services/study_chain/mix.py``) and the
hold they put on a fork's private network copy (reviewer conditions M1-M5, M7).

Every figure here is a round illustrative number."""

from __future__ import annotations

import json
import types

import pandas as pd
import pypsa
import pytest
from pandas.testing import assert_frame_equal

from services.study_chain import bundle as B
from services.study_chain import mix as M

# ── helpers ───────────────────────────────────────────────────────────────


def _net() -> pypsa.Network:
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=3, freq="h"))
    n.add("Bus", "b", carrier="AC")
    return n


def _flags(n) -> dict:
    """Every extendable flag and size of the four held frames."""
    out = {}
    for _cls, attr, size, flag, _low, high in M._FRAMES:
        df = getattr(n, attr)
        for name in df.index:
            out[(attr, name)] = (
                bool(df.at[name, flag]),
                float(df.at[name, size]),
                float(df.at[name, high]),
            )
    return out


def _add_split_store(n, name="st", *, carrier="battery", role=None, tier=None):
    bus = f"{name}_bus"
    n.add("Bus", bus, carrier="battery")
    n.add("Store", name, bus=bus, carrier=carrier, e_nom=20.0, e_nom_extendable=True)
    n.stores.at[name, "e_nom_opt"] = 75.0
    for lk, b0, b1, c in (
        (f"{name}_charger", "b", bus, "battery charger"),
        (f"{name}_discharger", bus, "b", "battery discharger"),
    ):
        n.add("Link", lk, bus0=b0, bus1=b1, carrier=c, p_nom=5.0, p_nom_extendable=True)
        n.links.at[lk, "p_nom_opt"] = 25.0
    for col in ("charger", "discharger"):
        if col not in n.stores.columns:
            n.stores[col] = ""
        n.stores.at[name, col] = f"{name}_{col}"
    if role is not None:
        n.stores["eh_bess_role"] = ""
        n.stores.at[name, "eh_bess_role"] = role
    if tier is not None:
        n.stores["smoothing_tier"] = False
        n.stores.at[name, "smoothing_tier"] = tier
    return n


#: The DC candidates' pack technologies, set where the template does not.
_DC_TECH = {
    ("generators", "genset_new"): "gas-genset",
    ("generators", "ccgt_new"): "ccgt",
    ("generators", "scgt_new"): "scgt",
    ("generators", "fuel_cell_new"): "sofc",
    ("storage_units", "bess_new"): "battery",
    ("storage_units", "bess_smoothing_new"): "battery",
}


@pytest.fixture(scope="module")
def dc_base():
    from models.flex_archetypes import DataCentreLoadSpec
    from project_templates import eh_templates as T

    spec = DataCentreLoadSpec.model_validate(
        {
            **T.dc_load_preset("eh_datacenter"),
            "ccgt_candidate": True,
            "scgt_candidate": True,
            "fuel_cell_candidate": "sofc",
        }
    )
    return T.build_eh_datacenter(load_spec=spec)


def _with_tech(n):
    for (attr, name), tech in _DC_TECH.items():
        df = getattr(n, attr)
        if (
            M.TECHNOLOGY not in df.columns
            or pd.isna(df.at[name, M.TECHNOLOGY])
            or not df.at[name, M.TECHNOLOGY]
        ):
            if M.TECHNOLOGY not in df.columns:
                df[M.TECHNOLOGY] = ""
            df.at[name, M.TECHNOLOGY] = tech
    return n


@pytest.fixture
def dc(dc_base):
    return _with_tech(dc_base.copy())


def _ext(n, attr, name) -> bool:
    df = getattr(n, attr)
    flag = "e_nom_extendable" if attr == "stores" else "p_nom_extendable"
    return bool(df.at[name, flag])


def _held(n, attr, name) -> bool:
    """Held (GK A F1): fixed at a built size above 0, or, with nothing built,
    gone from the private copy (validation refuses either asset at 0)."""
    df = getattr(n, attr)
    if name not in df.index:
        return True
    size, flag = (
        ("e_nom", "e_nom_extendable")
        if attr == "stores"
        else ("p_nom", "p_nom_extendable")
    )
    return not bool(df.at[name, flag]) and float(df.at[name, size]) > 0


# ── M1: the classes ───────────────────────────────────────────────────────


def test_technology_class_is_pinned():
    assert M.TECHNOLOGY_CLASS == {
        "scgt": "gas_simple_cycle",
        "ccgt": "gas_combined_cycle",
        "gas-genset": "genset",
        "sofc": "fuel_cell",
        "pemfc": "fuel_cell",
        "fuel-cell": "fuel_cell",
        "battery": "bess",
        "solar-utility": "pv",
        "solar-rooftop": "pv",
        "onwind": "wind",
        "diesel-genset": "diesel_genset",
        "electrolysis": "electrolysis",
    }


def test_every_technology_is_a_pack_id():
    from project_templates.eh_templates import TEMPLATE_PACK_VERSION
    from services.library.defaults_pack.pricing import load_defaults_pack

    pack = load_defaults_pack(TEMPLATE_PACK_VERSION).technologies()
    assert set(M.TECHNOLOGY_CLASS) <= set(pack)


def test_carrier_class_is_pinned():
    assert M.CARRIER_CLASS == {
        ("Generator", "solar"): "pv",
        ("Generator", "H2"): "fuel_cell",
        ("Generator", "gas"): None,
        ("Generator", ""): None,
        ("Link", "fuel_cell"): "fuel_cell",
        ("Link", "H2 Fuel Cell"): "fuel_cell",
        ("Link", "OCGT"): "gas_simple_cycle",
        ("Link", "CCGT"): "gas_combined_cycle",
        ("Link", "battery charger"): "bess",
        ("Link", "battery discharger"): "bess",
        ("StorageUnit", "battery"): "bess",
        ("Store", "battery"): "bess",
    }


def test_gas_generator_without_technology_has_no_class(dc_base):
    row = dc_base.generators.loc["genset_new"]
    if M.TECHNOLOGY in row.index:
        row = row.drop(M.TECHNOLOGY)
    assert row["carrier"] == "gas"
    assert M.class_of("Generator", row) is None
    assert (
        M.class_of("Generator", {"carrier": "gas", M.TECHNOLOGY: float("nan")}) is None
    )
    assert M.class_of("Generator", {"carrier": None}) is None


def test_technology_wins_over_carrier_and_unknown_technology_has_no_class():
    assert (
        M.class_of("Generator", {"carrier": "solar", M.TECHNOLOGY: "ccgt"}) == M.GAS_CC
    )
    assert M.class_of("Generator", {"carrier": "solar", M.TECHNOLOGY: "wind"}) is None
    assert M.class_of("Generator", {"carrier": "solar"}) == M.PV


def test_a_renamed_asset_classifies_the_same(dc):
    row = dc.generators.loc["ccgt_new"]
    dc.add(
        "Generator",
        "peaker_b7",
        bus=row["bus"],
        carrier=row["carrier"],
        p_nom=0.0,
        p_nom_extendable=True,
        p_nom_max=row["p_nom_max"],
    )
    dc.generators.at["peaker_b7", M.TECHNOLOGY] = row[M.TECHNOLOGY]
    assert (
        M.class_of("Generator", dc.generators.loc["peaker_b7"])
        == M.class_of("Generator", row)
        == M.GAS_CC
    )
    kept = dc.copy()
    M.apply_mix(kept, M.CC_BESS)
    assert _ext(kept, "generators", "peaker_b7") and _ext(
        kept, "generators", "ccgt_new"
    )
    held = dc.copy()
    M.apply_mix(held, M.SCGT_HEAVY)
    assert _held(held, "generators", "peaker_b7")
    assert _held(held, "generators", "ccgt_new")


# ── M2: the hold ──────────────────────────────────────────────────────────


def _gen(n):
    n.add("Generator", "x", bus="b", carrier="gas", p_nom=5.0, p_nom_extendable=True)
    n.generators[M.TECHNOLOGY] = ""
    n.generators.at["x", M.TECHNOLOGY] = "scgt"
    n.generators.at["x", "p_nom_opt"] = 12.0
    return (
        "generators",
        "p_nom",
        "p_nom_extendable",
        "p_nom_opt",
        "p_nom_min",
        M.FC_PV_BESS,
    )


def _link(n):
    n.add("Bus", "fuel")
    n.add(
        "Link",
        "x",
        bus0="fuel",
        bus1="b",
        carrier="OCGT",
        p_nom=5.0,
        p_nom_extendable=True,
    )
    n.links.at["x", "p_nom_opt"] = 12.0
    return "links", "p_nom", "p_nom_extendable", "p_nom_opt", "p_nom_min", M.CC_BESS


def _su(n):
    n.add(
        "StorageUnit", "x", bus="b", carrier="battery", p_nom=5.0, p_nom_extendable=True
    )
    n.storage_units.at["x", "p_nom_opt"] = 12.0
    return (
        "storage_units",
        "p_nom",
        "p_nom_extendable",
        "p_nom_opt",
        "p_nom_min",
        M.SCGT_HEAVY,
    )


def _store(n):
    _add_split_store(n, "x")
    return "stores", "e_nom", "e_nom_extendable", "e_nom_opt", "e_nom_min", M.SCGT_HEAVY


@pytest.mark.parametrize(
    "build", [_gen, _link, _su, _store], ids=["gen", "link", "su", "store"]
)
def test_held_asset_keeps_its_built_size_not_the_solved_one(build):
    n = _net()
    attr, size, flag, opt, _low, mix = build(n)
    df = getattr(n, attr)
    built = float(df.at["x", size])
    assert float(df.at["x", opt]) != built
    notes = M.apply_mix(n, mix)
    df = getattr(n, attr)
    assert not bool(df.at["x", flag])
    assert float(df.at["x", size]) == built
    assert "x" in notes[0]
    if attr == "stores":
        for lk in ("x_charger", "x_discharger"):
            assert not bool(n.links.at[lk, "p_nom_extendable"])
            assert float(n.links.at[lk, "p_nom"]) == 5.0


def test_a_held_store_holds_its_charger_and_discharger_whatever_their_carrier():
    n = _add_split_store(_net(), "x")
    # Links of a class the mix allows would otherwise be kept.
    n.links.loc[["x_charger", "x_discharger"], "carrier"] = "OCGT"
    M.apply_mix(n, M.SCGT_HEAVY)
    assert _held(n, "stores", "x")
    assert _held(n, "links", "x_charger")
    assert _held(n, "links", "x_discharger")


def test_future_vintage_candidate_is_held_at_zero():
    n = _net()
    n.add(
        "Generator",
        "later",
        bus="b",
        carrier="solar",
        p_nom=0.0,
        p_nom_extendable=True,
        build_year=2035,
    )
    n.generators.at["later", "p_nom_opt"] = 8.0
    M.apply_mix(n, M.SCGT_HEAVY)
    # Nothing built: gone from the private copy, and named (GK A F1).
    assert "later" not in n.generators.index


@pytest.mark.parametrize(
    "build", [_gen, _link, _su, _store], ids=["gen", "link", "su", "store"]
)
def test_minimum_above_built_is_refused_by_name_and_changes_nothing(build):
    n = _net()
    attr, size, _flag, _opt, low, mix = build(n)
    getattr(n, attr).at["x", low] = float(getattr(n, attr).at["x", size]) + 10.0
    # A second asset the mix would hold, to show nothing is held at all.
    n.add("Generator", "other", bus="b", carrier="", p_nom=1.0, p_nom_extendable=True)
    before = _flags(n)
    with pytest.raises(B.BundleError) as exc:
        M.apply_mix(n, mix)
    assert exc.value.code == "mix_hold_refused"
    assert "'x'" in exc.value.message
    assert _flags(n) == before


def test_unknown_mix_is_refused():
    with pytest.raises(B.BundleError) as exc:
        M.apply_mix(_net(), "all_nuclear")
    assert exc.value.code == "mix_overrides_invalid"


# ── M3: an asset with no class ────────────────────────────────────────────


def _unknown_net():
    n = _net()
    n.add("Generator", "mystery", bus="b", carrier="", p_nom=2.0, p_nom_extendable=True)
    return n


def test_restricted_mix_holds_and_names_an_asset_with_no_class():
    n = _unknown_net()
    notes = M.apply_mix(n, M.SCGT_HEAVY)
    assert _held(n, "generators", "mystery")
    assert any("held, no technology class: mystery" in s for s in notes)


def test_free_leaves_an_asset_with_no_class_extendable():
    n = _unknown_net()
    notes = M.apply_mix(n, M.FREE)
    assert _ext(n, "generators", "mystery")
    assert notes == [f"mix {M.MIXES[M.FREE]['label']}: every candidate may be built"]
    assert "every candidate may be built" in notes[0]


# ── M4: the load-side smoothing battery is kept by role ───────────────────


@pytest.mark.parametrize("mix", [M.SCGT_HEAVY, M.FC_PV_BESS, M.CC_BESS])
def test_smoothing_battery_is_kept_with_its_bounds(dc, mix):
    su = dc.storage_units
    lo, hi = (
        su.at["bess_smoothing_new", "p_nom_min"],
        su.at["bess_smoothing_new", "p_nom_max"],
    )
    M.apply_mix(dc, mix)
    su = dc.storage_units
    assert bool(su.at["bess_smoothing_new", "p_nom_extendable"])
    assert su.at["bess_smoothing_new", "p_nom_min"] == lo
    assert su.at["bess_smoothing_new", "p_nom_max"] == hi


def test_smoothing_battery_kept_by_role_not_class(dc):
    # Even with a technology outside the mix, the role keeps it.
    dc.storage_units.at["bess_smoothing_new", M.TECHNOLOGY] = "scgt"
    M.apply_mix(dc, M.FC_PV_BESS)
    assert _ext(dc, "storage_units", "bess_smoothing_new")


def test_scgt_heavy_on_the_dc_template(dc):
    M.apply_mix(dc, M.SCGT_HEAVY)
    assert _ext(dc, "generators", "genset_new") and _ext(dc, "generators", "scgt_new")
    for g in ("ccgt_new", "fuel_cell_new"):
        assert _held(dc, "generators", g)
    assert _held(dc, "storage_units", "bess_new")


def test_fc_pv_bess_on_the_dc_template(dc):
    M.apply_mix(dc, M.FC_PV_BESS)
    assert _ext(dc, "generators", "fuel_cell_new")
    assert _ext(dc, "storage_units", "bess_new")
    for g in ("genset_new", "ccgt_new", "scgt_new"):
        assert _held(dc, "generators", g)


def test_cc_bess_keeps_bess_and_ccgt_and_holds_the_other_gas(dc):
    notes = M.apply_mix(dc, M.CC_BESS)
    assert _ext(dc, "storage_units", "bess_new")
    assert _ext(dc, "generators", "ccgt_new")
    for g in ("genset_new", "scgt_new", "fuel_cell_new"):
        assert _held(dc, "generators", g)
        assert g not in dc.generators.index
    assert not any("no technology class" in s for s in notes)


def test_cc_bess_without_technology_holds_every_gas_candidate_by_name(dc_base):
    n = dc_base.copy()
    for attr in ("generators", "storage_units"):
        if M.TECHNOLOGY in getattr(n, attr).columns:
            getattr(n, attr)[M.TECHNOLOGY] = ""
    notes = M.apply_mix(n, M.CC_BESS)
    gas = ["genset_new", "ccgt_new", "scgt_new", "fuel_cell_new"]
    for g in gas:
        assert _held(n, "generators", g)
    unknown = next(s for s in notes if "no technology class" in s)
    for g in gas:
        assert g in unknown
    assert _ext(n, "storage_units", "bess_new")
    assert _ext(n, "storage_units", "bess_smoothing_new")


@pytest.mark.parametrize(
    "kw", [{"role": "load_side"}, {"tier": True}], ids=["role", "smoothing_tier"]
)
def test_load_side_split_store_and_its_links_are_kept(kw):
    n = _add_split_store(_net(), "smooth", **kw)
    notes = M.apply_mix(n, M.SCGT_HEAVY)
    assert _ext(n, "stores", "smooth")
    assert _ext(n, "links", "smooth_charger")
    assert _ext(n, "links", "smooth_discharger")
    assert "smooth" not in notes[0]


def test_split_store_without_a_load_side_role_is_held():
    n = _add_split_store(_net(), "shift", role="generation_side")
    M.apply_mix(n, M.SCGT_HEAVY)
    assert _held(n, "stores", "shift")
    assert _held(n, "links", "shift_charger")


def test_contradicting_store_role_is_refused():
    n = _add_split_store(_net(), "bad", role="generation_side", tier=True)
    with pytest.raises(B.BundleError) as exc:
        M.apply_mix(n, M.SCGT_HEAVY)
    assert exc.value.code == "mix_role_refused"


# ── M5: free is the base; the copy is private ─────────────────────────────


def _static(n) -> dict:
    return {k: n.components[k].static.copy() for k in n.components.keys()}


def test_free_gives_an_equal_network(dc):
    before = _static(dc)
    M.apply_mix(dc, M.FREE)
    after = _static(dc)
    assert before.keys() == after.keys()
    for k in before:
        assert_frame_equal(after[k], before[k], obj=k)


@pytest.mark.parametrize("mix", list(M.MIXES))
def test_apply_mix_on_a_copy_leaves_the_original(dc, mix):
    before = _static(dc)
    work = dc.copy()
    M.apply_mix(work, mix)
    for k, df in _static(dc).items():
        assert_frame_equal(df, before[k], obj=k)


def test_apply_overrides_runs_the_mix(dc):
    notes = B.apply_overrides(
        dc, {B.CANDIDATE_MIX: M.FC_PV_BESS}, member=None, scenarios=[]
    )
    assert _held(dc, "generators", "genset_new")
    assert notes and notes[0].startswith(f"mix {M.MIXES[M.FC_PV_BESS]['label']}")


# ── validate_overrides and check_forks ────────────────────────────────────


def test_validate_overrides_accepts_a_mix():
    assert M.validate_overrides({"candidate_mix": "cc_bess"}) == {
        "candidate_mix": "cc_bess"
    }


@pytest.mark.parametrize(
    "raw,words",
    [
        ({}, "candidate_mix is required"),
        (
            {"candidate_mix": "nuclear"},
            "candidate_mix must be one of scgt_heavy, cc_bess, fc_pv_bess, free",
        ),
        ({"candidate_mix": 3}, "candidate_mix must be one of"),
        (
            {"candidate_mix": "free", "load_growth": 1.2},
            "unknown override 'load_growth' (allowed: candidate_mix)",
        ),
        ("free", "the overrides must be an object"),
    ],
)
def test_validate_overrides_refuses(raw, words):
    with pytest.raises(B.BundleError) as exc:
        M.validate_overrides(raw)
    assert exc.value.code == "mix_overrides_invalid"
    assert words in exc.value.message


def test_check_forks_defaults_to_the_default_mixes_in_order():
    assert M.check_forks(None) == [{"candidate_mix": m} for m in M.DEFAULT_MIXES]
    assert M.DEFAULT_MIXES == ("scgt_heavy", "cc_bess", "fc_pv_bess", "free")


def test_check_forks_keeps_the_named_order():
    raw = ["free", "fc_pv_bess", "scgt_heavy"]
    assert M.check_forks(raw) == [{"candidate_mix": m} for m in raw]


@pytest.mark.parametrize(
    "raw,code",
    [
        (["free", "cc_bess"], "mix_comparison_fork_count"),
        (
            ["free", "cc_bess", "scgt_heavy", "fc_pv_bess", "free"],
            "mix_comparison_fork_count",
        ),
        ("free", "mix_comparison_fork_count"),
        ({"a": 1, "b": 2, "c": 3}, "mix_comparison_fork_count"),
        (["free", "cc_bess", "nuclear"], "mix_overrides_invalid"),
        (["free", "free", "cc_bess"], "mix_comparison_forks_not_distinct"),
    ],
)
def test_check_forks_refuses(raw, code):
    with pytest.raises(B.BundleError) as exc:
        M.check_forks(raw)
    assert exc.value.code == code
    if code == "mix_overrides_invalid":
        assert "mix 3:" in exc.value.message


# ── the scenario bundle's own validation ──────────────────────────────────

_MIX_REFUSAL = (
    "unknown override 'candidate_mix' (allowed: stress_member, load_growth, "
    "fuel_price, availability_target)"
)


def test_scenario_bundle_still_refuses_candidate_mix():
    assert B.override_problems({"candidate_mix": "free"}, []) == [_MIX_REFUSAL]
    with pytest.raises(B.BundleError) as exc:
        B.validate_overrides({"candidate_mix": "free"}, [])
    assert exc.value.code == "scenario_overrides_invalid"
    assert exc.value.message == _MIX_REFUSAL


def _meta_dir(tmp_path, meta):
    (tmp_path / "metadata.json").write_text(json.dumps(meta))
    return tmp_path


def test_read_overrides_accepts_candidate_mix(tmp_path):
    d = _meta_dir(tmp_path, {B.OVERRIDES_KEY: {"candidate_mix": "cc_bess"}})
    assert B.read_overrides(d) == ({"candidate_mix": "cc_bess"}, None)


def test_read_overrides_names_a_bad_mix(tmp_path):
    d = _meta_dir(tmp_path, {B.OVERRIDES_KEY: {"candidate_mix": "nuclear"}})
    got, problem = B.read_overrides(d)
    assert got is None
    assert "candidate_mix must be one of" in problem


# ── M7: the planned figures ───────────────────────────────────────────────


def _emitting_net(*, override: float | None):
    from services import fuel_curve

    n = _net()
    n.add("Carrier", "gas", co2_emissions=0.2)
    n.add("Generator", "gt", bus="b", carrier="gas", p_nom=10.0, efficiency=0.4)
    n.generators.at["gt", fuel_curve.SLOPE] = 3.0
    n.generators.at["gt", fuel_curve.NO_LOAD] = 0.0
    n.generators.at["gt", fuel_curve.PRICE] = 30.0
    n.generators_t.p = pd.DataFrame({"gt": [10.0, 10.0, 10.0]}, index=n.snapshots)
    if override is not None:
        n.generators_t["eh_co2_t_per_mwh"] = pd.DataFrame(
            {"gt": [override] * 3}, index=n.snapshots
        )
    return n


def test_co2_is_the_front_figure_and_the_override_wins_over_the_fuel_curve():
    from services.adequacy import front
    from services.adequacy.metrics import horizon_years

    n = _emitting_net(override=0.5)
    got = M._co2(n)
    years = horizon_years(n)
    assert got["reason"] is None
    assert got["value"] == pytest.approx(front._co2(n, [])[0])
    assert got["value"] == pytest.approx(30.0 * 0.5 / years)
    slope_based = 30.0 * 0.2 * 3.0 / years
    assert got["value"] != pytest.approx(slope_based)


def test_co2_without_override_follows_the_fuel_curve_slope():
    from services.adequacy.metrics import horizon_years

    n = _emitting_net(override=None)
    assert M._co2(n)["value"] == pytest.approx(30.0 * 0.2 * 3.0 / horizon_years(n))


def test_co2_that_cannot_be_read_is_none_with_a_reason():
    n = _net()  # no dispatch
    got = M._co2(n)
    assert got["value"] is None
    assert got["reason"] == "the emissions cannot be read off the solved network"


def test_cfe_without_commercial_set_up_is_none_never_zero():
    n = _emitting_net(override=None)
    got = M._cfe(n, types.SimpleNamespace(commercial=None))
    assert got["value"] is None
    assert got["reason"] == "no commercial set-up: the CFE score needs one"


def test_planned_figures_reads_none_with_reasons():
    n = _emitting_net(override=None)
    figs = M.planned_figures(n, types.SimpleNamespace(commercial=None), 0.9999)
    assert set(figs) == {"availability", "co2_t_per_yr", "cfe"}
    for key, f in figs.items():
        assert (f["value"] is None) == (f["reason"] is not None), key
    assert figs["cfe"]["value"] is None
    # This network has no critical bus, so no availability diagram.
    assert figs["availability"]["value"] is None
    assert figs["availability"]["reason"].startswith(
        "the planned design has no availability"
    )


def test_figure_is_never_a_non_finite_number():
    for bad in (float("nan"), float("inf"), None, "1"):
        f = M._figure(bad, None)
        assert f["value"] is None and f["reason"]


# ── GK A F1a-1/F1a-3: a candidate held at 0 MW solves at exactly 0 ────────


def _held_at_zero_net(*, committable: bool) -> pypsa.Network:
    """An allowed SCGT and a far cheaper fuel cell candidate, a converter
    Link candidate and a battery, none built: only the hold keeps the cheap
    ones out of the solve."""
    n = _net()
    n.add("Load", "l", bus="b", p_set=[10.0, 12.0, 8.0])
    n.add(
        "Generator",
        "sc",
        bus="b",
        carrier="gas",
        p_nom_extendable=True,
        capital_cost=100.0,
        marginal_cost=50.0,
    )
    n.add(
        "Generator",
        "fc",
        bus="b",
        carrier="gas",
        p_nom_extendable=True,
        capital_cost=1.0,
        marginal_cost=1.0,
        committable=committable,
        p_min_pu=0.3 if committable else 0.0,
    )
    n.generators[M.TECHNOLOGY] = ["scgt", "sofc"]
    n.add("Bus", "fuel")
    n.add(
        "Generator",
        "fuel_supply",
        bus="fuel",
        carrier="H2",
        p_nom=50.0,
        marginal_cost=0.0,
    )
    n.generators.at["fuel_supply", M.TECHNOLOGY] = "pemfc"
    n.add(
        "Link",
        "fc_link",
        bus0="fuel",
        bus1="b",
        carrier="fuel_cell",
        p_nom_extendable=True,
        capital_cost=1.0,
    )
    n.add(
        "StorageUnit",
        "bat",
        bus="b",
        carrier="battery",
        p_nom_extendable=True,
        capital_cost=1.0,
        max_hours=2.0,
    )
    return n


@pytest.mark.parametrize("committable", [False, True], ids=["lp", "uc"])
def test_a_candidate_held_at_zero_is_not_built_and_costs_nothing(committable):
    n = _held_at_zero_net(committable=committable)
    M.apply_mix(n, M.SCGT_HEAVY)
    assert "fc" not in n.generators.index
    assert "fc_link" not in n.links.index
    assert "bat" not in n.storage_units.index
    status, _ = n.optimize(solver_name="highs")
    assert status == "ok"
    # Only the SCGT is built: capex 100 x 12 MW, fuel 50 x 30 MWh.
    assert n.objective == pytest.approx(100.0 * 12.0 + 50.0 * 30.0)


def test_a_store_held_at_zero_goes_with_its_charger_and_discharger():
    n = _add_split_store(_net(), "x")
    n.add("Load", "l", bus="b", p_set=1.0)
    n.stores.at["x", "e_nom"] = 0.0
    n.links.loc[["x_charger", "x_discharger"], "p_nom"] = 0.0
    notes = M.apply_mix(n, M.SCGT_HEAVY)
    assert "x" not in n.stores.index
    assert not {"x_charger", "x_discharger"} & set(n.links.index)
    # Its dedicated bus goes too; the shared bus stays (GK A R1).
    assert list(n.buses.index) == ["b"]
    assert n.meta[M.REMOVED_META] == [
        ["Link", "x_charger"],
        ["Link", "x_discharger"],
        ["Store", "x"],
        ["Bus", "x_bus"],
    ]
    assert notes[0].endswith("held at their built size: none")
    assert notes[1].endswith("not built in this mix: x_charger, x_discharger, x")


# ── GK A F2a-1: a candidate capped at 0 is not on offer ───────────────────


def test_a_candidate_capped_at_zero_is_not_offered():
    n = _held_at_zero_net(committable=False)
    assert M.FC_PV_BESS in M.offered(n)
    n.generators.at["fc", "p_nom_max"] = 0.0
    n.links.at["fc_link", "p_nom_max"] = 0.0
    assert M.FC_PV_BESS not in M.offered(n)
    assert M.SCGT_HEAVY in M.offered(n) and M.FREE in M.offered(n)


# ── GK A F2a-2/F2a-4: the offer and its refusals, engine level ────────────


def test_a_default_dc_project_offers_scgt_heavy_and_free_only():
    from models.flex_archetypes import DataCentreLoadSpec
    from project_templates import eh_templates as T

    spec = DataCentreLoadSpec.model_validate(T.dc_load_preset("eh_datacenter"))
    assert M.offered(T.build_eh_datacenter(load_spec=spec)) == [M.SCGT_HEAVY, M.FREE]


def test_the_dc_template_with_its_candidates_on_offers_every_mix(dc_base):
    assert M.offered(dc_base) == list(M.MIXES)


def test_too_few_offered_is_refused_naming_what_to_turn_on():
    with pytest.raises(B.BundleError) as exc:
        M.forks_for(None, [M.SCGT_HEAVY, M.FREE])
    assert (exc.value.code, exc.value.status) == ("mix_comparison_too_few_offered", 409)
    assert exc.value.message == (
        "Only 2 of the candidate mixes can be compared on this project; a comparison "
        "needs 3. Add a combined-cycle gas turbine (CCGT) or a fuel cell to the network as a "
        "unit that the plan may build (for a data centre, turn it on under “Backup and "
        "power”), then make the comparison again."
    )


def test_a_named_mix_that_is_not_offered_is_refused_by_name():
    raw = [M.SCGT_HEAVY, M.CC_BESS, M.FREE]
    with pytest.raises(B.BundleError) as exc:
        M.forks_for(raw, [M.SCGT_HEAVY, M.FC_PV_BESS, M.FREE])
    assert (exc.value.code, exc.value.status) == ("mix_not_offered", 409)
    assert exc.value.message == (
        "the Combined cycle + BESS mix has nothing of its own to build: add "
        "a combined-cycle gas turbine (CCGT) to the network as a unit that the plan may "
        "build (for a data centre, turn it on under “Backup and power”)"
    )


def test_the_offered_default_forks_are_in_slot_order(dc_base):
    forks = M.forks_for(None, M.offered(dc_base))
    assert [f[B.CANDIDATE_MIX] for f in forks] == list(M.DEFAULT_MIXES)


# ── acceptance: each mix on the DC template solves and shows its figures ──


@pytest.mark.parametrize("mix", list(M.MIXES))
def test_each_mix_on_the_dc_template_solves_with_availability_and_co2(dc_base, mix):
    import math

    n = dc_base.copy()
    M.apply_mix(n, mix)
    status, condition = n.optimize(solver_name="highs")
    assert (status, condition) == ("ok", "optimal")
    assert math.isfinite(n.objective) and n.objective > 0
    figures = M.planned_figures(n, {}, 0.9999)
    assert 0.0 < figures["availability"]["value"] <= 1.0
    assert figures["co2_t_per_yr"]["value"] >= 0.0
    # No commercial set-up on a bare template: None with its reason, never 0.
    assert figures["cfe"]["value"] is None and figures["cfe"]["reason"]


# ── GK A R1-R5: the removal is whole, named, unpriced and leaves the base ─

_DC_CANDIDATES = {
    "genset_new": M.SCGT_HEAVY,  # removed by a mix without gensets
    "ccgt_new": M.CC_BESS,
    "scgt_new": M.SCGT_HEAVY,
    "fuel_cell_new": M.FC_PV_BESS,
}


def _references(n) -> set[str]:
    """Every bus or component name any component of ``n`` points at."""
    out: set[str] = set()
    for _cls, attr in (*M._ONE_PORTS, *M._BRANCHES):
        df = getattr(n, attr)
        for col in M._bus_columns(df):
            out |= {v for v in df[col].astype(str) if v}
    return out


@pytest.mark.parametrize("mix", [M.SCGT_HEAVY, M.CC_BESS, M.FC_PV_BESS])
def test_r1_each_removal_on_the_template_leaves_a_consistent_network(dc_base, mix):
    n = dc_base.copy()
    M.apply_mix(n, mix)
    gone = M.removed_names(n)
    assert gone, "every restricted mix removes a template candidate"
    n.consistency_check(strict=None)
    assert not gone & _references(n)
    for _cls, attr in (*M._ONE_PORTS, *M._BRANCHES):
        assert not gone & set(getattr(n, attr).index)
    assert _references(n) <= set(n.buses.index)


@pytest.mark.parametrize("name,keeps", list(_DC_CANDIDATES.items()))
def test_r1_each_dc_candidate_type_is_removed_by_a_mix_that_excludes_it(
    dc_base, name, keeps
):
    for mix in (M.SCGT_HEAVY, M.CC_BESS, M.FC_PV_BESS):
        n = dc_base.copy()
        notes = M.apply_mix(n, mix)
        if mix == keeps or (mix == M.SCGT_HEAVY and name in ("genset_new", "scgt_new")):
            assert name in n.generators.index
        else:
            assert name not in n.generators.index
            assert name in M.removed_names(n)
            assert any(
                s.startswith(f"mix {M.label(mix)}: {M.NOT_BUILT}: ") and name in s
                for s in notes
            )


def test_r2_a_setting_or_sidecar_naming_a_removed_asset_is_a_note():
    n = _held_at_zero_net(committable=False)
    M.apply_mix(n, M.SCGT_HEAVY)
    sources = {
        "solver settings": {
            "firm_power_unit_mw": {"fc": 5.0},
            "scuc_contingencies": ["sc"],
        },
        "island_config.json": {"critical_loads": ["l"], "ride_through": ["bat"]},
        "adequacy_common_cause.json": {"groups": [{"members": ["fc_link", "sc"]}]},
        "adequacy_maintenance.json": {"windows": []},
    }
    assert M.named_not_built(n, sources) == [
        "solver settings names fc: not built in this mix",
        "island_config.json names bat: not built in this mix",
        "adequacy_common_cause.json names fc_link: not built in this mix",
    ]


def test_r2_no_note_on_a_network_the_mix_did_not_touch():
    n = _held_at_zero_net(committable=False)
    assert M.removed_names(n) == frozenset()
    assert M.named_not_built(n, {"solver settings": {"x": ["fc"]}}) == []


def test_r3_a_removed_candidate_costs_nothing_in_the_forks_lifecycle_cost():
    from services.solver_service import SolverConfig
    from services.study_chain import lifecycle_cost as LC

    n = _held_at_zero_net(committable=False)
    M.apply_mix(n, M.SCGT_HEAVY)
    n.optimize(solver_name="highs")
    lc = LC.from_network(n, SolverConfig())
    # Hand sum: the SCGT's capex 100 x 12 MW over the 3 h of a year the
    # snapshots cover, and its fuel 50 x 30 MWh; nothing for the removed ones.
    capex = 100.0 * 12.0 * 3.0 / 8760.0
    assert lc.by_term.get("capex", 0.0) == pytest.approx(capex, abs=1e-5)
    assert sum(lc.by_term.values()) == pytest.approx(capex + 1500.0, abs=1e-5)


def test_r4_the_rbd_is_built_from_the_copy_without_the_removed_units(dc_base):
    from services.adequacy.rbd import template_rbd

    n = dc_base.copy()
    M.apply_mix(n, M.CC_BESS)
    text = json.dumps(template_rbd(n), default=str)
    for name in M.removed_names(n):
        assert f'"{name}"' not in text


def test_r5_the_base_keeps_every_candidate_and_its_fingerprint(dc_base):
    from services import workflow_tools
    from services.solver_service import SolverConfig

    def fp(n):
        ctx = types.SimpleNamespace(
            network=n,
            solver_state={"solver_config": SolverConfig()},
            storage_dir=None,
            user_ts={},
            network_revision=0,
        )
        return workflow_tools._network_input_fingerprint(ctx)

    before, names = fp(dc_base), set(dc_base.generators.index)
    for mix in M.MIXES:
        M.apply_mix(dc_base.copy(), mix)
    assert fp(dc_base) == before and set(dc_base.generators.index) == names
    assert M.REMOVED_META not in (dc_base.meta or {})


def test_a_diesel_genset_is_in_no_restricted_mix_and_the_notes_say_so():
    n = _net()
    n.add("Load", "l", bus="b", p_set=1.0)
    n.add("Generator", "dg", bus="b", carrier="oil", p_nom=0.0, p_nom_extendable=True)
    n.generators[M.TECHNOLOGY] = "diesel-genset"
    for mix in (M.SCGT_HEAVY, M.CC_BESS, M.FC_PV_BESS):
        m = n.copy()
        notes = M.apply_mix(m, mix)
        assert "dg" not in m.generators.index
        assert notes[-1] == (
            f"mix {M.label(mix)}: dg: a diesel genset is in no restricted mix "
            "(the gensets of the gas simple-cycle mix are gas gensets)"
        )
    m = n.copy()
    M.apply_mix(m, M.FREE)
    assert "dg" in m.generators.index


def test_a_removed_store_keeps_the_other_links_on_its_bus():
    """mp-code-review 1: only the Store's own charger and discharger go; a
    built electrolyser and an allowed fuel cell on its bus stay."""
    n = _net()
    n.add("Load", "l", bus="b", p_set=1.0)
    n.add("Bus", "h2", carrier="H2")
    n.add(
        "Link", "electrolyser", bus0="b", bus1="h2", carrier="electrolysis", p_nom=60.0
    )
    n.add(
        "Store", "h2_storage", bus="h2", carrier="H2", e_nom=0.0, e_nom_extendable=True
    )
    n.add(
        "Link",
        "fuel_cell",
        bus0="h2",
        bus1="b",
        carrier="fuel_cell",
        p_nom_extendable=True,
    )
    n.links[M.TECHNOLOGY] = ""
    n.links.at["fuel_cell", M.TECHNOLOGY] = "fuel-cell"
    M.apply_mix(n, M.FC_PV_BESS)
    assert "h2_storage" not in n.stores.index
    assert {"electrolyser", "fuel_cell"} <= set(n.links.index)
    assert bool(n.links.at["fuel_cell", "p_nom_extendable"])
    assert float(n.links.at["electrolyser", "p_nom"]) == 60.0
    assert "h2" in n.buses.index
