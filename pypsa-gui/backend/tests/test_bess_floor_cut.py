# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""DC chain 73: a BESS requirement above the solved plant becomes a floor cut the next round closes.

GK A (62) plan conditions T1-T5 and D1-D9 (`.scratch/dc-template-study-chain/issues/73-*.md`). Generic
engineering values only (SAGC-1)."""

from __future__ import annotations

import json
import logging
import math

import pandas as pd
import pytest

from services.adequacy import bess_four_stage as bfs
from services.adequacy import sizing_loop as sl
from services.adequacy import sizing_loop_runner as slr
from services.adequacy.bess_four_stage import Drivers, StringReliability, Unit
from services.solver import bess_roles
from services.solver import sizing_cuts as sc
from services.solver_service import SolverConfig
from services.solver.envelope_floors import tag_store
from tests.test_sizing_loop_runner import _config, _fingerprints, _inputs, _tiny

pytestmark = pytest.mark.filterwarnings("ignore::FutureWarning")

REL = StringReliability(q=0.02, mttr_hours=24.0, source="assumed")
BACKUP = {
    "strings": 4,
    "strings_n": 3,
    "string_mw": 5.0,
    "p_mw": 20.0,
    "e_usable_mwh_per_string": 2.0,
    "redundancy": "N+1",
}
FLOOR_KEYS = sorted(bfs.FLOOR_KEYS.values())


@pytest.fixture(autouse=True)
def _quiet():
    """The solver's INFO lines off for this module only."""
    logging.disable(logging.INFO)
    yield
    logging.disable(logging.NOTSET)


# ── T1: every new key is a floor; a lower proposal never loosens it ────────────


@pytest.mark.parametrize("key", FLOOR_KEYS)
def test_each_bess_key_is_a_floor_and_a_lower_proposal_leaves_it(key):
    assert sl.CUT_DIRECTIONS[key] == "floor"
    merged, changed = sl.merge_cuts({key: 10.0}, {key: 5.0})
    assert merged == {key: 10.0} and changed == set()
    merged, changed = sl.merge_cuts({key: 10.0}, {key: 12.0})
    assert merged == {key: 12.0} and changed == {key}


def test_the_lp_floors_and_the_table_keys_are_one_list():
    assert set(sc.BESS_FLOORS) | {"bess_load_strings"} == set(FLOOR_KEYS)
    assert {(g, q) for g, q in sc.BESS_FLOORS.values()} == {
        gq for gq, k in bfs.FLOOR_KEYS.items() if k != "bess_load_strings"
    }
    assert all(bfs.FLOOR_KEYS[gq] == k for k, gq in sc.BESS_FLOORS.items())


# ── T5: the string count rounds up, never down ─────────────────────────────────


@pytest.mark.parametrize(
    "value, strings",
    [(4, 4), (4.0, 4), (4.2, 5), (4.999, 5), (4 + 1e-12, 4), (4 + 1e-6, 5), (0, 0)],
)
def test_the_string_floor_rounds_up_by_hand(value, strings):
    assert bfs.strings_floor(value) == strings


def test_held_strings_count_only_whole_strings_the_plant_covers():
    # 5 MW and 2 MWh a string: 39.5 MW covers 7.9 strings, so 7 are held, never 8.
    assert bfs.held_strings(BACKUP, 9, 39.5, 100.0) == 7
    assert (
        bfs.held_strings(BACKUP, 9, 100.0, 15.0) == 7
    )  # the energy binds: 7.5 strings
    assert bfs.held_strings(BACKUP, 9, 45.0, 18.0) == 9  # covered: the floor
    assert (
        bfs.held_strings(BACKUP, 9, 10.0, 4.0) == 4
    )  # never below the backup's own strings
    assert (
        bfs.held_strings(BACKUP, None, 100.0, 100.0) == 4
    )  # no floor held: the backup's, as before


# ── floor_cuts: the requirement, never above it; only where a unit can be sized ──


def _load_unit(p=10.0, e=8.0, **kw):
    return Unit(name="ls", role="load_side", p_mw=p, e_nom_mwh=e, **kw)


def test_a_short_group_proposes_its_requirement_and_strings_round_up():
    d = Drivers(backup=BACKUP, availability_target=0.99999, string_reliability=REL)
    t = bfs.size([_load_unit()], d)
    q = t["groups"]["load_side"]["quantities"]
    cuts = bfs.floor_cuts(t)
    assert q["strings"]["short"] and cuts["bess_load_strings"] == q["strings"]["value"]
    for key, quantity in (
        ("bess_load_p_mw", "power_mw"),
        ("bess_load_e_mwh", "energy_mwh"),
        ("bess_load_mva", "inverter_mva"),
    ):
        assert (
            cuts[key] == q[quantity]["value"] > q[quantity]["held"]
        )  # D6: never above the requirement
    assert not any(k.startswith("bess_gen") for k in cuts)


def test_no_shortfall_proposes_nothing_and_a_group_without_units_proposes_nothing():
    assert (
        bfs.floor_cuts(
            bfs.size([_load_unit(p=50.0, e=50.0)], Drivers(smoothing_power_mw=10.0))
        )
        == {}
    )
    # Backup strings with no load-side unit: short against nothing the LP sizes, so no cut.
    t = bfs.size(
        [Unit(name="g", role="generation_side", p_mw=5.0, e_nom_mwh=5.0)],
        Drivers(backup=BACKUP, availability_target=0.99999, string_reliability=REL),
    )
    assert t["groups"]["load_side"]["quantities"]["strings"]["short"]
    assert bfs.floor_cuts(t) == {}


def test_d6_a_plant_at_the_floors_proposes_nothing_higher():
    """Stage 4's string lift depends only on the backup and the target; the duration floor and the reactive
    need read the held plant, so a plant at round 1's floors must not ask for more."""
    d = Drivers(
        backup=BACKUP,
        availability_target=0.99999,
        string_reliability=REL,
        smoothing_power_mw=12.0,
    )
    u1 = _load_unit(p=10.0, e=8.0, s_x_mva=2.0, min_hours=1.0)
    cuts = bfs.floor_cuts(bfs.size([u1], d))
    p, e = cuts["bess_load_p_mw"], cuts["bess_load_e_mwh"]
    s_x = cuts["bess_load_mva"] - p
    u2 = _load_unit(p=p, e=max(e, p * 1.0), s_x_mva=s_x, min_hours=1.0)
    d2 = Drivers(**{**d.__dict__, "strings_floor": cuts["bess_load_strings"]})
    t2 = bfs.size([u2], d2)
    assert bfs.floor_cuts(t2) == {}
    assert all(not q["short"] for q in t2["groups"]["load_side"]["quantities"].values())


# ── T4 / D1 / D2: one reader of a Store's role ─────────────────────────────────


def _stores(**cols):
    return pd.DataFrame(cols, index=pd.Index(["a"], name="Store"))


@pytest.mark.parametrize(
    "role, tier, expected",
    [
        ("", 1.0, ("load_side", bess_roles.DERIVED)),
        ("", 0.0, ("", bess_roles.UNSET)),
        ("generation_side", 0.0, ("generation_side", bess_roles.EXPLICIT)),
        ("both", 1.0, ("both", bess_roles.EXPLICIT)),
        ("load_side", 1.0, ("load_side", bess_roles.EXPLICIT)),
    ],
)
def test_store_role_explicit_wins_and_smoothing_tier_derives_load_side(
    role, tier, expected
):
    assert (
        bess_roles.store_role_source(
            _stores(eh_bess_role=[role], smoothing_tier=[tier]), "a"
        )
        == expected
    )


def test_store_role_without_columns_is_unset():
    assert bess_roles.store_role_source(_stores(e_nom=[1.0]), "a") == (
        "",
        bess_roles.UNSET,
    )


def test_d1_an_explicit_non_smoothing_role_on_a_smoothing_tier_store_is_refused_by_name():
    with pytest.raises(
        ValueError, match=r"Store a: eh_bess_role = 'generation_side'.*smoothing_tier"
    ):
        bess_roles.store_role(
            _stores(eh_bess_role=["generation_side"], smoothing_tier=[1.0]), "a"
        )


def _sizes_of(n):
    out = {}
    for s in n.stores.index:
        out[f"charger:{s}"] = 10.0
        out[f"store:{s}"] = 20.0
    return out


def test_t4_the_table_puts_derived_stores_load_side_and_names_them():
    n = _tiny()
    t = bfs.size(
        bfs.units_from_network(n, _sizes_of(n)), Drivers(smoothing_power_mw=1.0)
    )
    assert t["groups"]["load_side"]["units"] == ["energy", "highC"]
    assert t["groups"]["generation_side"]["units"] == []
    assert t["notes"] == [
        bfs.DERIVED_ROLE_NOTE.format(column="eh_bess_role", names="energy, highC")
    ]


def test_d1_an_explicit_generation_side_store_sits_in_the_generation_group():
    n = _tiny()
    tag_store(n, "highC", smoothing_tier=False)
    n.stores["eh_bess_role"] = ["", "generation_side"]
    t = bfs.size(
        bfs.units_from_network(n, _sizes_of(n)), Drivers(smoothing_power_mw=1.0)
    )
    assert t["groups"]["generation_side"]["units"] == ["highC"]
    assert t["groups"]["load_side"]["units"] == ["energy"]
    assert t["notes"] == [
        bfs.DERIVED_ROLE_NOTE.format(column="eh_bess_role", names="energy")
    ]


def test_d1_the_table_refuses_a_contradicting_store_with_its_reason():
    n = _tiny()
    n.stores["eh_bess_role"] = ["", "generation_side"]  # highC is still smoothing_tier
    with pytest.raises(
        bfs.BessFourStageError, match="Store highC: eh_bess_role = 'generation_side'"
    ):
        bfs.units_from_network(n, _sizes_of(n))


# ── sizing_cuts: what the rows cannot hold is refused before the solve (D4, D5, D3) ──


def _tagged_tiny(cuts, **kw):
    n = _tiny(**kw)
    sc.tag_cuts(n, "trafo", cuts)
    return n


def test_a_floor_with_no_store_in_its_group_is_refused():
    with pytest.raises(
        sc.SizingCutsRefusal,
        match="bess_gen_p_mw = 5 is set but no split Store is in the "
        "generation_side group",
    ):
        sc._check(_tagged_tiny({"bess_gen_p_mw": 5.0}))


def _cap_chargers(n, mw):
    chargers = n.links.index.str.endswith(" charger")
    n.links.loc[chargers, "p_nom_max"] = mw


def _cap_stores(n, mwh):
    n.stores["e_nom_max"] = mwh


@pytest.mark.parametrize(
    "key, setup, cap",
    [
        ("bess_load_p_mw", lambda n: _cap_chargers(n, 7.0), 14.0),  # 2 x 7 MW
        (
            "bess_load_mva",
            lambda n: _cap_chargers(n, 5.0),
            12.0,
        ),  # 2 x 5 MW x (1 + PCS r_max 0.2)
        (
            "bess_load_e_mwh",
            lambda n: _cap_stores(n, 10.0),
            None,
        ),  # 10 MWh x each usable window
    ],
)
def test_d4_a_floor_above_the_groups_caps_is_refused_with_group_key_floor_and_cap(
    key, setup, cap
):
    n = _tagged_tiny({key: 1000.0})
    setup(n)
    if cap is None:
        cap = sum(
            10.0 * (n.stores.at[s, "e_max_pu"] - n.stores.at[s, "e_min_pu"])
            for s in n.stores.index
        )
    with pytest.raises(
        sc.SizingCutsRefusal,
        match=rf"the load_side group's {key} floor 1000 is above what its stores can reach, {cap:g}",
    ):
        sc._check(n)


def test_d4_fixed_sizes_count_as_their_cap():
    n = _tagged_tiny({"bess_load_p_mw": 50.0})
    for ch in ("energy charger", "highC charger"):
        n.links.loc[ch, ["p_nom_extendable", "p_nom"]] = [False, 10.0]
    with pytest.raises(
        sc.SizingCutsRefusal, match="floor 50 is above what its stores can reach, 20"
    ):
        sc._check(n)
    n.links.loc["trafo", "cut_bess_load_p_mw"] = 20.0
    assert sc._check(n)[1]["cut_bess_load_p_mw"] == 20.0


def test_d3_a_time_varying_usable_window_is_refused_for_an_energy_floor():
    n = _tagged_tiny({"bess_load_e_mwh": 5.0})
    n.stores_t.e_max_pu["energy"] = pd.Series(0.9, index=n.snapshots)
    with pytest.raises(
        sc.SizingCutsRefusal,
        match=r"store\(s\) energy have a time-varying e_min_pu/e_max_pu",
    ):
        sc._check(n)


def test_d5_the_floors_live_on_the_one_cut_link_and_copies_are_refused():
    n = _tagged_tiny({"bess_load_p_mw": 5.0})
    assert sc._check(n)[0] == "trafo"
    sc.tag_cuts(n, "energy charger", {"bess_load_p_mw": 6.0})
    with pytest.raises(
        sc.SizingCutsRefusal, match="all carry sizing cut tags; one grid connection"
    ):
        sc._check(n)


def test_a_network_with_only_a_bess_floor_still_builds_its_rows():
    n = _tagged_tiny({"bess_load_p_mw": 5.0})
    link, tags = sc._check(n)
    assert link == "trafo" and tags == {"cut_bess_load_p_mw": 5.0}
    assert sc._wrap_with_sizing_cuts(n, None) is not None


# ── T2: the fingerprint, appended only when a floor is set ─────────────────────


def test_t2_no_bess_floor_adds_nothing_to_the_fingerprint():
    n = _tagged_tiny({"import_cap_mw": 90.0})
    assert sc.bess_cut_tags(n) == []
    assert sc.sizing_cuts_tags(n)[1].columns.tolist() == list(sc.LINK_COLUMNS)


def test_t2_a_bess_floor_and_the_roles_it_groups_by_enter_the_fingerprint():
    cfg = _config()
    n = _tagged_tiny({"import_cap_mw": 90.0})
    before = _fingerprints(n, cfg)
    sc.tag_cuts(n, "trafo", {"bess_load_p_mw": 30.0})
    with_floor = _fingerprints(n, cfg)
    assert with_floor[0] != before[0] and with_floor[1] != before[1]
    labels = [label for label, _ in sc.bess_cut_tags(n)]
    assert labels == ["sizing-cuts-bess/1", "sizing-cuts-bess-roles/1"]
    sc.tag_cuts(n, "trafo", {"bess_load_p_mw": 31.0})
    assert _fingerprints(n, cfg) != with_floor
    sc.tag_cuts(n, "trafo", {"bess_load_p_mw": 30.0})
    assert _fingerprints(n, cfg) == with_floor
    n.stores["eh_bess_role"] = ["both", ""]  # a role the rows group by moves the hash
    assert _fingerprints(n, cfg) != with_floor


# ── D3 / D8: the runner's own tagging, the real rows, real HiGHS ───────────────


def test_d3_d8_the_rows_hold_exactly_what_the_table_reads_and_the_floor_binds():
    n = _tiny()
    tag_store(n, "highC", smoothing_tier=False)
    n.stores["eh_bess_role"] = ["", "generation_side"]
    # A usable window below 1, so the row's e_max_pu - e_min_pu coefficient is seen (D9).
    n.stores["e_min_pu"], n.stores["e_max_pu"] = 0.1, 0.95
    # A plain Store with no charger is no split storage: in no group, in no row.
    n.add("Store", "plain", bus="mv", e_nom=5.0)
    n.stores.loc["highC", ["pcs_r_max", "pcs_capital_cost"]] = float(
        "nan"
    )  # no PCS: its MVA is its P alone
    cuts = {
        "bess_load_p_mw": 60.0,
        "bess_load_e_mwh": 50.0,
        "bess_load_mva": 75.0,
        "bess_gen_p_mw": 20.0,
        "bess_gen_e_mwh": 30.0,
        "bess_gen_mva": 26.0,
    }
    inp = _inputs()
    res = slr.solve_once(
        n, _config(), inp, {"cuts": cuts, "frozen": {}}, reduce=False, undo=[]
    )
    assert res["status"] in ("ok", "optimal")
    solved = res["network"]
    table = slr._bess_table(solved, res["sizes"], inp, None)
    for key, (group, quantity) in sc.BESS_FLOORS.items():
        lhs = float(solved.model.constraints[f"Sizing-{key}"].lhs.solution.sum())
        held = table["groups"][group]["quantities"][quantity]["held"]
        assert lhs == pytest.approx(held, rel=1e-9, abs=1e-9), key
        assert held >= cuts[key] - 1e-6, key
    # The inverter floor binds: the LP buys exactly the floor.
    assert table["groups"]["load_side"]["quantities"]["inverter_mva"][
        "held"
    ] == pytest.approx(75.0, rel=1e-6)


# ── acceptance: a table shortfall becomes a floor cut and the next round closes it ──


def test_acceptance_the_shortfall_is_cut_and_the_next_round_closes_it():
    out = slr.run_sizing(_tiny(), _config(), _inputs())
    first = {c["name"]: c for c in out["rounds"][0]["checks"]}[slr.BESS_CHECK]
    assert not first["ok"] and set(first["cut"]) == {"bess_load_p_mw", "bess_load_mva"}
    second = {c["name"]: c for c in out["rounds"][1]["checks"]}[slr.BESS_CHECK]
    assert second["ok"] and second["cut"] == {}  # D6: nothing higher in round 2
    assert out["status"] == "converged"
    assert all(out["cuts"][k] == v for k, v in first["cut"].items())
    quantities = out["bess_requirement"]["groups"]["load_side"]["quantities"]
    assert not any(q["short"] for q in quantities.values())


def test_acceptance_with_the_controller_alone_a_floor_closes_the_next_round():
    """The pure loop with a stub LP that buys exactly the held floors: round 1 short, round 2 closed."""
    d = Drivers(smoothing_power_mw=12.0, smoothing_energy_mwh=6.0)

    def solve(state):
        p = max(5.0, state["cuts"].get("bess_load_p_mw", 0.0))
        e = max(4.0, state["cuts"].get("bess_load_e_mwh", 0.0))
        return {
            "status": "ok",
            "condition": "optimal",
            "cost_eur": 100.0 + p + e,
            "sizes": {"p": p, "e": e},
        }

    def forward(result, state):
        t = bfs.size([_load_unit(p=result["sizes"]["p"], e=result["sizes"]["e"])], d)
        cut = bfs.floor_cuts(t)
        return [{"name": slr.BESS_CHECK, "ok": not cut, "lever": "cut", "cut": cut}]

    out = sl.run_sizing_loop(solve, forward)
    assert out["status"] == "converged" and len(out["rounds"]) == 2
    assert out["cuts"] == {
        "bess_load_p_mw": 12.0,
        "bess_load_e_mwh": 6.0,
        "bess_load_mva": 12.0,
    }


# ── D7 / T3: a refused table is named; no battery or no shortfall is master's run ──


def test_d7_a_refused_table_on_a_network_with_batteries_is_named_in_the_checks():
    out = slr.run_sizing(
        _tiny(), _config(), _inputs(backup_sizing={**BACKUP, "p_mw": -1.0})
    )
    check = {c["name"]: c for c in out["rounds"][0]["checks"]}[slr.BESS_CHECK]
    assert (
        check["skipped"]
        and check["note"].startswith("could not be checked: ")
        and "negative" in check["note"]
    )
    assert slr.BESS_CHECK in out["not_run"]


def _master_forward(monkeypatch):
    monkeypatch.setattr(slr, "_bess_check", lambda *a: None)


def _strip(out):
    def drop(v):
        if isinstance(v, dict):
            return {
                k: drop(x)
                for k, x in v.items()
                if k not in ("solve_s", "forward_s", "seconds")
            }
        return [drop(x) for x in v] if isinstance(v, list) else v

    return json.dumps(drop(out), sort_keys=True, default=str)


@pytest.mark.parametrize(
    "case", ["no_battery", "no_battery_refused_table", "no_shortfall"]
)
def test_t3_d7_without_battery_or_shortfall_the_run_is_masters(monkeypatch, case):
    if case == "no_shortfall":
        n = (
            _tiny()
        )  # unset roles, no smoothing tier: generation side holds what it solved
        for s in n.stores.index:
            tag_store(n, s, smoothing_tier=False)
        cfg = _config()
    else:
        n, cfg = (
            _tiny(storage=False),
            SolverConfig(),
        )  # no store to hold the backup floor
    inp = (
        _inputs(backup_sizing={**BACKUP, "p_mw": -1.0})
        if case == "no_battery_refused_table"
        else _inputs()
    )
    on = slr.run_sizing(n, cfg, inp)
    assert on["rounds"][0]["status"] in ("ok", "optimal"), on["verdict"]
    assert all(
        c["name"] != slr.BESS_CHECK for r in on["rounds"] for c in r.get("checks", [])
    )
    _master_forward(monkeypatch)
    off = slr.run_sizing(n, cfg, inp)
    assert _strip(on) == _strip(off)


def test_the_check_and_table_stay_plain_json():
    out = slr.run_sizing(_tiny(), _config(), _inputs())
    assert (
        json.loads(json.dumps(out["rounds"][0]["checks"][-1]))
        == out["rounds"][0]["checks"][-1]
    )
    assert math.isfinite(out["cuts"]["bess_load_p_mw"])


# ── D9: tests for the mutants the first run left alive ─────────────────────────


def test_bess_group_stores_skips_stores_without_a_charger():
    import pypsa

    n = pypsa.Network()
    n.add("Bus", "b")
    n.add("Store", "s", bus="b", e_nom=1.0, smoothing_tier=1.0)
    assert sc.bess_group_stores(n, "load_side") == []  # no charger column at all
    n2 = _tiny()
    n2.add("Store", "plain", bus="mv", e_nom=1.0, smoothing_tier=1.0)
    assert sc.bess_group_stores(n2, "load_side") == ["energy", "highC"]
    n2.stores.loc["plain", "charger"] = "nowhere"
    assert sc.bess_group_stores(n2, "load_side") == ["energy", "highC"]
    labels = sc.bess_cut_tags(_tagged_tiny({"bess_load_p_mw": 1.0}))
    assert labels[1][1].index.tolist() == ["energy", "highC"]


def test_the_rows_refuse_a_contradicting_store_role_by_name():
    n = _tagged_tiny({"bess_load_p_mw": 5.0})
    n.stores["eh_bess_role"] = ["", "generation_side"]  # highC is still smoothing_tier
    with pytest.raises(
        sc.SizingCutsRefusal, match="Store highC: eh_bess_role = 'generation_side'"
    ):
        sc._check(n)


def test_a_zero_floor_asks_nothing_even_with_no_store_in_its_group():
    n = _tagged_tiny({"bess_gen_p_mw": 0.0})
    assert sc._check(n)[1] == {"cut_bess_gen_p_mw": 0.0}


def test_d4_the_energy_cap_reads_the_usable_window_and_mva_counts_only_pcs_stores():
    n = _tagged_tiny({"bess_load_e_mwh": 1000.0})
    n.stores["e_nom_max"], n.stores["e_min_pu"], n.stores["e_max_pu"] = 10.0, 0.2, 0.7
    with pytest.raises(
        sc.SizingCutsRefusal, match=r"can reach, 10$"
    ):  # 2 x 10 MWh x 0.5
        sc._check(n)
    n = _tagged_tiny({"bess_load_mva": 1000.0})
    _cap_chargers(n, 5.0)
    n.stores.loc["highC", "pcs_r_max"] = float("nan")  # no PCS oversize on highC
    with pytest.raises(sc.SizingCutsRefusal, match=r"can reach, 11$"):  # 5 x 1.2 + 5
        sc._check(n)


def test_the_held_lhs_of_fixed_stores_is_a_number_without_pcs_rows():
    from types import SimpleNamespace

    n = _tiny()
    for ch in ("energy charger", "highC charger"):
        n.links.loc[ch, ["p_nom_extendable", "p_nom"]] = [False, 10.0]
    m = SimpleNamespace(variables={})
    stores = sc.bess_group_stores(n, "load_side")
    assert sc.bess_held_lhs(n, m, "bess_load_mva", stores) == 20.0
    assert sc.bess_held_lhs(n, m, "bess_load_p_mw", stores) == 20.0


def test_fixed_stores_at_the_floor_solve_with_no_row():
    n = _tiny()
    for ch in ("energy charger", "highC charger"):
        n.links.loc[ch, ["p_nom_extendable", "p_nom"]] = [False, 30.0]
    res = slr.solve_once(
        n,
        _config(),
        _inputs(),
        {"cuts": {"bess_load_p_mw": 50.0}, "frozen": {}},
        reduce=False,
        undo=[],
    )
    assert res["status"] in ("ok", "optimal")
    assert "Sizing-bess_load_p_mw" not in res["network"].model.constraints


def test_the_strings_cut_is_a_whole_count_and_the_others_are_the_requirement():
    d = Drivers(
        backup=BACKUP,
        availability_target=0.99999,
        string_reliability=REL,
        smoothing_power_mw=12.3,
    )
    t = bfs.size([_load_unit(s_x_mva=1.0)], d)
    cuts = bfs.floor_cuts(t)
    assert isinstance(cuts["bess_load_strings"], int)
    q = t["groups"]["load_side"]["quantities"]
    assert (
        cuts["bess_load_mva"]
        == q["inverter_mva"]["value"]
        != int(q["inverter_mva"]["value"])
    )
    # A generation group holds no strings, even with a backup given.
    assert t["groups"]["generation_side"]["quantities"]["strings"]["held"] is None
    g = bfs.size([Unit(name="g", role="generation_side", p_mw=5.0, e_nom_mwh=5.0)], d)
    assert g["groups"]["generation_side"]["quantities"]["strings"]["held"] is None


def test_held_strings_skip_a_zero_per_string_size():
    assert bfs.held_strings({**BACKUP, "string_mw": 0.0}, 9, 0.0, 18.0) == 9
    assert (
        bfs.held_strings({**BACKUP, "e_usable_mwh_per_string": 0.0}, 9, 30.0, 0.0) == 6
    )


def _solved_split(roles=("", ""), tiers=(1.0, 1.0)):
    n = _tiny()
    n.stores["eh_bess_role"] = list(roles)
    n.stores["smoothing_tier"] = list(tiers)
    return n


@pytest.mark.parametrize(
    "roles, tiers, sizes, present",
    [
        (("", ""), (1.0, 0.0), {"charger:energy": 1.0}, True),
        (
            ("", ""),
            (1.0, 0.0),
            {"charger:highC": 1.0},
            False,
        ),  # the flagged store is not solved split
        (
            ("", "both"),
            (0.0, 0.0),
            {"charger:highC": 1.0},
            True,
        ),  # an explicit role, no tier
        (
            ("", "  "),
            (0.0, 0.0),
            {"charger:highC": 1.0},
            False,
        ),  # a blank role is unset
        (("", ""), (0.0, 0.0), {"charger:energy": 1.0, "charger:highC": 1.0}, False),
    ],
)
def test_d7_a_battery_is_a_set_role_or_a_smoothing_tier_on_a_solved_split_store(
    roles, tiers, sizes, present
):
    assert slr._bess_present(_solved_split(roles, tiers), sizes) is present


def test_d7_a_nan_role_is_unset():
    n = _solved_split(tiers=(0.0, 0.0))
    n.stores["eh_bess_role"] = [float("nan"), float("nan")]
    assert slr._bess_present(n, {"charger:energy": 1.0}) is False


def test_without_a_bess_floor_held_a_met_table_adds_no_check(monkeypatch):
    met = bfs.size([_load_unit(p=50.0, e=50.0)], Drivers(smoothing_power_mw=10.0))
    monkeypatch.setattr(slr, "_bess_table", lambda *a: met)
    assert slr._bess_check(None, _inputs(), {"cuts": {"p_floor_mw": 40.0}}, {}) is None
    held = slr._bess_check(
        None, _inputs(), {"cuts": {"p_floor_mw": 40.0, "bess_load_p_mw": 10.0}}, {}
    )
    assert held["ok"] and held["cut"] == {}


def test_the_verdict_table_reads_the_held_strings_floor(monkeypatch):
    seen = []
    monkeypatch.setattr(
        slr,
        "_bess_table",
        lambda n, sizes, inp, floor: seen.append(floor) or {"groups": {}},
    )
    slr.bess_requirement(
        None,
        {"final": {"sizes": {"x": 1.0}}, "cuts": {"bess_load_strings": 7}},
        _inputs(),
    )
    slr.bess_requirement(
        None, {"final": {"sizes": {"x": 1.0}}, "cuts": None}, _inputs()
    )
    slr.bess_requirement(None, {"final": {"sizes": {"x": 1.0}}}, _inputs())
    assert seen == [7, None, None]


def test_the_fingerprint_roles_cover_only_split_stores():
    n = _tagged_tiny({"bess_load_p_mw": 1.0})
    n.add("Store", "plain", bus="mv", e_nom=1.0)  # no charger: not hashed as a battery
    assert sc.bess_cut_tags(n)[1][1].index.tolist() == ["energy", "highC"]
    n.stores = n.stores.drop(columns="charger")  # no charger column at all
    assert sc.bess_cut_tags(n)[1][1].index.tolist() == []
