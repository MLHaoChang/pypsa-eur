"""DC chain 21: focused tests that kill the mutation survivors in
``services/study_chain/mix.py`` and the mix ranking of
``services/study/option_ranking.py``.

Every figure here is a round illustrative number."""

from __future__ import annotations

import types

import pandas as pd
import pypsa
import pytest

from services.study import option_ranking as R
from services.study_chain import bundle as B
from services.study_chain import mix as M

# ── helpers (copied, not imported, from the mix test modules) ─────────────


def _net() -> pypsa.Network:
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=3, freq="h"))
    n.add("Bus", "b", carrier="AC")
    n.add("Load", "site", bus="b", p_set=10.0)
    return n


def _add_split_store(
    n,
    name="st",
    *,
    e_nom=20.0,
    store_ext=True,
    p_nom=5.0,
    link_ext=True,
    role=None,
    bus=None,
):
    bus = bus or f"{name}_bus"
    if bus not in n.buses.index:
        n.add("Bus", bus, carrier="battery")
    n.add(
        "Store",
        name,
        bus=bus,
        carrier="battery",
        e_nom=e_nom,
        e_nom_extendable=store_ext,
    )
    for lk, b0, b1, c in (
        (f"{name}_charger", "b", bus, "battery charger"),
        (f"{name}_discharger", bus, "b", "battery discharger"),
    ):
        n.add(
            "Link",
            lk,
            bus0=b0,
            bus1=b1,
            carrier=c,
            p_nom=p_nom,
            p_nom_extendable=link_ext,
        )
    if role is not None:
        if "eh_bess_role" not in n.stores.columns:
            n.stores["eh_bess_role"] = ""
        n.stores.at[name, "eh_bess_role"] = role
    return n


def _held_note(notes):
    return next(x for x in notes if "held at their built size" in x)


# ── 1: an unbuilt held Store takes its fixed charger and discharger ───────


def test_unbuilt_store_removes_its_fixed_links():
    n = _add_split_store(_net(), e_nom=0.0, p_nom=0.0, link_ext=False)
    M.apply_mix(n, M.SCGT_HEAVY)
    assert "st" not in n.stores.index
    assert "st_charger" not in n.links.index
    assert "st_discharger" not in n.links.index
    assert "st_bus" not in n.buses.index
    assert {"st", "st_charger", "st_discharger"} <= M.removed_names(n)


# ── 2: a dedicated Store goes with the held Link that fed it ──────────────


def _gas_link_to_far_store(n, *, far_load=False, e_nom=0.0):
    n.add("Bus", "far", carrier="gas")
    n.add("Store", "fs", bus="far", carrier="gas", e_nom=e_nom, e_nom_extendable=False)
    if far_load:
        n.add("Load", "far_load", bus="far", p_set=1.0)
    n.add(
        "Link",
        "ocgt",
        bus0="b",
        bus1="far",
        carrier="OCGT",
        p_nom=0.0,
        p_nom_extendable=True,
    )
    return n


def test_held_link_takes_its_dedicated_store_and_bus():
    n = _gas_link_to_far_store(_net())
    M.apply_mix(n, M.FC_PV_BESS)
    assert "ocgt" not in n.links.index
    assert "fs" not in n.stores.index
    assert "far" not in n.buses.index
    assert {"ocgt", "fs", "far"} <= M.removed_names(n)


def test_held_link_leaves_a_built_store_and_its_bus():
    # GK A (64) A1: a Store with energy built is fixed, never cascaded.
    n = _gas_link_to_far_store(_net(), e_nom=10.0)
    M.apply_mix(n, M.FC_PV_BESS)
    assert "ocgt" not in n.links.index
    assert "fs" in n.stores.index and "far" in n.buses.index
    assert M.removed_names(n) == {"ocgt"}


def test_bus_with_a_load_keeps_its_store():
    n = _gas_link_to_far_store(_net(), far_load=True)
    M.apply_mix(n, M.FC_PV_BESS)
    assert "ocgt" not in n.links.index
    assert "fs" in n.stores.index
    assert "far" in n.buses.index
    assert "far_load" in n.loads.index


# ── 3: technology_problem ─────────────────────────────────────────────────


def test_unknown_technology_is_named():
    got = M.technology_problem("bogus")
    assert got is not None and "'bogus'" in got


@pytest.mark.parametrize("value", ["", None, float("nan"), *M.TECHNOLOGY_CLASS])
def test_blank_or_known_technology_is_fine(value):
    assert M.technology_problem(value) is None


# ── 4, 5: forks_for ───────────────────────────────────────────────────────


def test_forks_for_without_offer_is_check_forks():
    assert M.forks_for(None, None) == M.check_forks(None)


def test_exactly_min_forks_offered_is_accepted():
    have = list(M.DEFAULT_MIXES[: M.MIN_FORKS])
    assert M.MIN_FORKS == 3
    got = M.forks_for(None, have)
    assert [f[B.CANDIDATE_MIX] for f in got] == have
    assert M.forks_for(have, have) == got


# ── 6: offered_on_disk ────────────────────────────────────────────────────


def test_offered_on_disk_without_network_is_none(tmp_path):
    assert M.offered_on_disk(tmp_path) is None


# ── 7: validate_overrides ─────────────────────────────────────────────────


@pytest.mark.parametrize("raw", [None, {"candidate_mix": ["free"]}])
def test_bad_overrides_raise_bundle_error(raw):
    with pytest.raises(B.BundleError) as exc:
        M.validate_overrides(raw)
    assert exc.value.code == "mix_overrides_invalid"


# ── 8: a malformed StorageUnit role is refused by name ────────────────────


def test_malformed_storage_unit_role_is_refused():
    n = _net()
    n.add(
        "StorageUnit",
        "su",
        bus="b",
        carrier="battery",
        p_nom=5.0,
        p_nom_extendable=True,
    )
    n.storage_units["eh_bess_role"] = "bogus"
    with pytest.raises(B.BundleError) as exc:
        M.apply_mix(n, M.SCGT_HEAVY)
    assert exc.value.code == "mix_role_refused"
    assert "bogus" in exc.value.message


# ── 9: a smoothing Store with hourly credit is held ───────────────────────


def test_smoothing_store_with_hourly_credit_is_held():
    n = _add_split_store(_net(), role="both")
    notes = M.apply_mix(n, M.SCGT_HEAVY)
    assert not bool(n.stores.at["st", "e_nom_extendable"])
    assert "st" in _held_note(notes)


# ── 10: a held Store's Link is held only when extendable and not kept ─────


def test_held_store_leaves_fixed_links_out_of_the_hold():
    n = _add_split_store(_net(), link_ext=False)
    notes = M.apply_mix(n, M.SCGT_HEAVY)
    assert (
        _held_note(notes)
        == f"mix {M.label(M.SCGT_HEAVY)}: held at their built size: st"
    )


def test_held_store_leaves_links_kept_by_role_alone():
    n = _add_split_store(_net(), "keep", role="load_side", bus="shared")
    n = _add_split_store(n, "st", role="generation_side", bus="shared")
    notes = M.apply_mix(n, M.SCGT_HEAVY)
    assert not bool(n.stores.at["st", "e_nom_extendable"])
    for lk in ("keep_charger", "keep_discharger", "st_charger", "st_discharger"):
        assert bool(n.links.at[lk, "p_nom_extendable"]), lk
    assert (
        _held_note(notes)
        == f"mix {M.label(M.SCGT_HEAVY)}: held at their built size: st"
    )


# ── 11: the held note ─────────────────────────────────────────────────────


def test_held_note_lists_names():
    n = _net()
    n.add("Generator", "g1", bus="b", carrier="H2", p_nom=5.0, p_nom_extendable=True)
    n.add("Generator", "g2", bus="b", carrier="H2", p_nom=5.0, p_nom_extendable=True)
    notes = M.apply_mix(n, M.SCGT_HEAVY)
    assert (
        _held_note(notes)
        == f"mix {M.label(M.SCGT_HEAVY)}: held at their built size: g1, g2"
    )


def test_held_note_says_none_when_empty():
    notes = M.apply_mix(_net(), M.SCGT_HEAVY)
    assert notes[0] == f"mix {M.label(M.SCGT_HEAVY)}: held at their built size: none"


# ── 12: offered() without a maximum column ────────────────────────────────


def test_offered_without_max_column():
    gens = pd.DataFrame(
        {"p_nom_extendable": [True], "eh_technology": ["scgt"], "carrier": ["gas"]},
        index=["g"],
    )
    empty = pd.DataFrame()
    n = types.SimpleNamespace(
        generators=gens, links=empty, storage_units=empty, stores=empty
    )
    assert M.offered(n) == [M.SCGT_HEAVY, M.FREE]


# ── 13: _cfe with a stubbed score ─────────────────────────────────────────


def _stub_cfe(monkeypatch, got):
    from services.results import cfe_score

    monkeypatch.setattr(cfe_score, "compute_cfe_score", lambda n, cfg: got)


def _period(score=0.5, load=100.0, matched=50.0):
    return {"score": score, "load_mwh": load, "matched_mwh": matched}


@pytest.mark.parametrize(
    "per_period",
    [{"2030": _period(score=None)}, {}],
    ids=["score_none", "no_periods"],
)
def test_cfe_without_an_established_period(monkeypatch, per_period):
    _stub_cfe(monkeypatch, {"per_period": per_period, "flags": []})
    got = M._cfe(None, None)
    assert got["value"] is None
    assert got["reason"] == "the site load of a period is not established"


def test_cfe_grid_share_missing_is_assumed(monkeypatch):
    _stub_cfe(
        monkeypatch,
        {"per_period": {"2030": _period()}, "flags": ["grid_cfe_share_missing"]},
    )
    got = M._cfe(None, None)
    assert got["value"] == 0.5 and got["reason"] is None
    assert got["assumed"] == [M.CFE_GRID_ASSUMED]


def test_cfe_without_flag_assumes_nothing(monkeypatch):
    _stub_cfe(monkeypatch, {"per_period": {"2030": _period()}, "flags": []})
    got = M._cfe(None, None)
    assert got["value"] == 0.5
    assert got["assumed"] == []


def test_cfe_with_zero_load(monkeypatch):
    _stub_cfe(
        monkeypatch,
        {"per_period": {"2030": _period(load=0.0, matched=0.0)}, "flags": []},
    )
    got = M._cfe(None, None)
    assert got["value"] is None
    assert got["reason"] == "no site load"


# ── option_ranking helpers ────────────────────────────────────────────────


def _fig(value, **extra):
    return {
        "value": value,
        "reason": None if value is not None else "not read",
        **extra,
    }


def _fork(oid, *, cost=1.0e6, avail=0.99, meets=True, co2=100.0, cfe=0.5):
    art = f"art-{oid}"
    result = {
        "artefact_id": art,
        "lifecycle_cost": {"total": cost},
        "figures": {
            "availability": _fig(avail, meets_target=meets),
            "co2_t_per_yr": _fig(co2),
            "cfe": _fig(cfe),
        },
    }
    return {
        "option_id": oid,
        "label": f"Mix {oid}",
        "mix": oid,
        "state": {
            "stages": [
                {
                    "stage": "planning",
                    "status": "done",
                    "freshness": "fresh",
                    "record": {"artefacts": [{"id": art}]},
                }
            ]
        },
        "result": result,
    }


def _rank(*forks):
    return R.rank_mixes(R.mix_figures(list(forks)))


def _pareto(out):
    return {r["option_id"]: r["pareto"] for r in out["rows"]}


# ── 14, 15: pareto ────────────────────────────────────────────────────────


def test_cheaper_and_more_available_are_both_undominated():
    out = _rank(_fork("a", cost=1.0e6, avail=0.99), _fork("b", cost=2.0e6, avail=0.999))
    assert _pareto(out) == {"a": R.UNDOMINATED, "b": R.UNDOMINATED}


def test_equal_cost_higher_availability_dominates():
    out = _rank(_fork("a", avail=0.999), _fork("b", avail=0.99))
    assert _pareto(out) == {"a": R.UNDOMINATED, "b": R.DOMINATED}


# ── 16: meets_target needs a value ────────────────────────────────────────


def test_meets_target_without_value_reads_false():
    f = _fork("a", avail=None, meets=True)
    row = R.mix_figures([f])[0]
    assert row["meets_target"] is False


# ── 17, 18: too few and the rule ──────────────────────────────────────────


def test_one_costed_mix_none_lacking():
    with pytest.raises(R.VariantError) as exc:
        _rank(_fork("a"))
    assert exc.value.kind == "mix_too_few_forks"
    assert exc.value.message.endswith("Left out: none.")


def test_rule_says_listed_last_only_with_a_lacking_mix():
    full = _rank(_fork("a"), _fork("b", cost=2.0e6))
    assert "listed last" not in full["rule"]
    short = _rank(_fork("a"), _fork("b", cost=2.0e6), _fork("c", cost=None))
    assert "listed last" in short["rule"]
    assert short["rows"][-1]["option_id"] == "c"


def test_a_store_with_an_unknown_role_is_refused_by_name():
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=3, freq="h"))
    n.add("Bus", "b")
    n.add("Store", "st", bus="b", carrier="battery", e_nom=1.0, e_nom_extendable=True)
    n.stores["eh_bess_role"] = "bogus"
    with pytest.raises(B.BundleError) as exc:
        M.apply_mix(n, M.SCGT_HEAVY)
    assert exc.value.code == "mix_role_refused"


def test_an_availability_that_raises_is_a_reason_not_a_failed_stage(monkeypatch):
    from services.adequacy import rbd

    def boom(_n, **_kw):
        raise RuntimeError("diagram broke")

    monkeypatch.setattr(rbd, "template_rbd", boom)
    n = pypsa.Network()
    fig = M._availability(n, 0.9999)
    assert fig["value"] is None
    assert fig["reason"] == "the planned design's availability could not be read"
