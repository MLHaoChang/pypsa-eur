# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""E4-20 (owner, PROOF-SPARE-1): the backup proof runs with the spare gensets
out, as it always did for the battery strings."""

from __future__ import annotations

import copy

import numpy as np
import pytest

from services.adequacy import dc_backup
from services.adequacy.site_peak import firm_genset_mw, gensets_out
from tests.test_dc_backup import _bk, _flat_site, _run


def _site(sizes, *, unit_mw=None, spare=None):
    """10 MW of critical load for 24 h; one genset per entry of ``sizes``."""
    n, island = _flat_site()
    n.remove("Generator", "g1")
    island["units"].pop("g1")
    for i, mw in enumerate(sizes, 1):
        n.add("Generator", f"g{i}", bus="site", p_nom=mw, marginal_cost=200.0)
        island["units"][f"g{i}"] = {"kind": "genset"}
        if unit_mw:
            island["units"][f"g{i}"]["unit_mw"] = {
                "value": unit_mw,
                "source": "assumed",
            }
    if spare is not None:
        island["requirements"]["genset_redundancy_n"] = {
            "value": spare,
            "source": "assumed",
        }
    return n, island


def _out(sizes, tier, **kw):
    n, island = _site(sizes, **kw)
    return gensets_out(n, island, tier)


@pytest.mark.parametrize(
    "sizes,tier,out",
    [
        ([2.0, 3.0, 4.0], "N", {}),
        ([2.0, 3.0, 4.0], "N+1", {"g3": 4.0}),
        ([2.0] * 6, "2N", {"g1": 2.0, "g2": 2.0, "g3": 2.0}),
        # five units are not two complete halves: the larger half is out
        ([2.0] * 5, "2N", {"g1": 2.0, "g2": 2.0, "g3": 2.0}),
        ([], "N+1", {}),
    ],
)
def test_the_tier_says_how_many_units_are_out(sizes, tier, out):
    assert _out(sizes, tier).mw == out


def test_a_genset_of_several_units_loses_one_unit():
    got = _out([10.0, 4.0], "N+1", unit_mw=5.0)
    assert got.mw == {"g1": 5.0}
    # 12 MW of 5 MW units is 5 + 5 + 2; the largest go first
    assert _out([12.0], "2N", unit_mw=5.0).mw == {"g1": 10.0}
    # 25 MW of 10 MW units: 10, 10, then 5
    for spare, mw in ((1, 10.0), (2, 20.0), (3, 25.0)):
        assert _out([25.0], "N", unit_mw=10.0, spare=spare).mw == {"g1": mw}


@pytest.mark.parametrize("mw,units", [(20.0, 4), (20.000001, 4), (20.1, 5), (1e-6, 0)])
def test_a_rest_of_solver_noise_is_no_unit(mw, units):
    from services.adequacy.site_peak import genset_units_in_service

    n, island = _site([mw], unit_mw=5.0)
    got = genset_units_in_service(n, island, ["g1"], "ALL")
    assert len(got) == units
    assert sum(size for size, _g in got) == pytest.approx(mw if units else 0, abs=1e-12)
    # and a candidate the solver left at almost nothing is no spare
    n, island = _site([5.0, 1e-6], spare=1)
    assert gensets_out(n, island, "2N").mw == {"g1": 5.0}
    assert len(genset_units_in_service(n, island, ["g1", "g2"], "ALL")) == 1


@pytest.mark.live_solve
@pytest.mark.parametrize("mw", [20.0, 20.000001])
def test_a_full_second_set_passes_with_or_without_solver_noise(mw):
    """Units of 5 MW and 10 MW of load: two units have to be enough."""
    proof = _proof([mw], "2N", unit_mw=5.0)
    assert proof["verdict"] == "pass", proof["reason"]


def test_a_halved_fleet_of_unequal_units_says_what_it_assumes():
    assert "does not say which gensets form a half" in _out([4.0, 3.0], "2N").notes[0]
    assert _out([4.0, 4.0], "2N").notes == ()


def test_a_genset_without_a_size_is_no_spare_and_an_unknown_size_stays_unknown():
    n, island = _site([0.0, 5.0], spare=1)
    assert gensets_out(n, island, "N+1").mw == {"g2": 5.0}
    n.generators.loc["g1", "p_nom"] = float("nan")
    assert np.isnan(firm_genset_mw(n, island)[0])


def test_a_fixed_genset_changed_after_a_solve_counts_at_its_nameplate(monkeypatch):
    n, island = _site([5.0, 4.0], spare=0)
    monkeypatch.setattr(type(n), "is_solved", property(lambda self: True))
    n.generators["p_nom_opt"] = 9.0
    assert firm_genset_mw(n, island)[0] == 9.0
    n.generators.loc["g2", "p_nom_extendable"] = True
    assert dc_backup.fleet_mw(n, island) == 5.0 + 9.0


def _staged(sizes, retired=(), **kw):
    """The site in 2030 and 2040; the gensets ``retired`` have reached their end by 2040."""
    import pandas as pd

    n, island = _site(sizes, **kw)
    n.set_snapshots(
        pd.MultiIndex.from_product([[2030, 2040], n.snapshots], names=["period", "t"])
    )
    n.investment_periods = [2030, 2040]
    n.generators.loc[list(retired), ["build_year", "lifetime"]] = [2025, 10.0]
    return n, island


def test_a_retired_genset_is_no_spare():
    n, island = _staged([9.0, 5.0, 4.0], ["g1"], spare=1)
    assert gensets_out(n, island, "N+1", period=2030).mw == {"g1": 9.0}
    assert gensets_out(n, island, "N+1", period=2040).mw == {"g2": 5.0}
    assert firm_genset_mw(n, island, period=2030)[0] == 9.0
    # without a period: the one with the least
    assert firm_genset_mw(n, island)[0] == 4.0


@pytest.mark.parametrize(
    "tier,spare,count,words",
    [
        ("N+1", 2, 2, "one spare genset"),
        ("N+1", 0, 1, "one spare genset"),
        ("N", 1, 1, "no spare genset"),
        ("2N", 1, 3, "a full second set of gensets"),
    ],
)
def test_two_settings_that_differ_take_the_stricter_and_say_so(
    tier, spare, count, words
):
    got = _out([2.0] * 6, tier, spare=spare)
    assert sum(got.mw.values()) == 2.0 * count
    (note,) = got.notes
    said = {0: "no spare genset", 1: "1 spare genset", 2: "2 spare gensets"}[spare]
    assert f"asks for {words}, the island settings for {said}:" in note
    assert note.endswith("change “Genset redundancy (N+k)” in the island settings.")
    assert f"tested with {count} out" in note


@pytest.mark.parametrize("spare", [None, 1])
def test_settings_that_agree_or_are_not_stated_are_no_conflict(spare):
    got = _out([2.0] * 6, "N+1", spare=spare)
    assert got.notes == () and got.mw == {"g1": 2.0}


def test_the_firm_gensets_are_the_fleet_less_the_same_units():
    n, island = _site([5.0, 4.0, 3.0], spare=1)
    assert firm_genset_mw(n, island)[0] == 7.0
    assert firm_genset_mw(n, island, "2N")[0] == 3.0


def _proof(sizes, tier, mode="genset", energy_scale=1.0, **kw):
    n, island = _site(sizes, **kw)
    load = np.full(24, 10.0)
    bk = _bk(mode=mode, autonomy_h=4.0, ride_through_s=0.0)
    sizing = dc_backup.size_bess(
        load,
        firm_genset_mw=firm_genset_mw(n, island, tier)[0],
        backup=bk,
        redundancy=tier,
        years=10,
    )
    window = dc_backup.outage_window(load, np.ones(24), 4.0)
    return dc_backup._proof(
        n, island, sizing, bk, window, energy_scale=energy_scale, **_run()
    )


@pytest.mark.live_solve
@pytest.mark.parametrize(
    "count,tier,verdict,short",
    [
        (5, "N", "pass", 0.0),
        (5, "N+1", "fail", 2.0 * 4),
        (6, "N+1", "pass", 0.0),
        (10, "2N", "pass", 0.0),
        (9, "2N", "fail", 2.0 * 4),
        (1, "N+1", "fail", 10.0 * 4),
    ],
)
def test_the_genset_row_is_proved_with_its_spare_out(count, tier, verdict, short):
    """Units of 2 MW against 10 MW for 4 h (one unit of 10 MW in the last case)."""
    sizes = [2.0] * count if count > 1 else [10.0]
    proof = _proof(sizes, tier)
    assert proof["verdict"] == verdict
    assert proof["window_unserved_mwh"] == pytest.approx(short, abs=1e-5)
    # the fleet the cost leg prices keeps the spare
    assert proof["genset_fleet_mw"] == pytest.approx(sum(sizes))
    out = sum(u["mw"] for u in proof["gensets_out"])
    assert proof["genset_in_service_mw"] == pytest.approx(sum(sizes) - out)


@pytest.mark.live_solve
@pytest.mark.parametrize("scale,verdict", [(1.0, "pass"), (0.99, "fail")])
def test_the_hybrid_row_is_proved_in_the_case_its_strings_were_sized_for(
    scale, verdict
):
    proof = _proof([5.0, 5.0], "N+1", "hybrid", energy_scale=scale)
    assert proof["verdict"] == verdict
    assert [u["name"] for u in proof["gensets_out"]] == ["g1"]


@pytest.mark.live_solve
@pytest.mark.parametrize("last,verdict", [(5.0, "fail"), (10.0, "pass")])
def test_the_proof_takes_out_a_genset_that_can_still_run(last, verdict):
    """2040: g1 (12 MW) has retired. The largest left (10 MW) is out, so ``last`` carries 10 MW."""
    n, island = _staged([12.0, 10.0, last], ["g1"])
    bk = _bk(mode="genset", autonomy_h=4.0, ride_through_s=0.0)
    load = np.full(48, 10.0)
    sizing = dc_backup.size_bess(
        load, firm_genset_mw=0.0, backup=bk, redundancy="N+1", years=10
    )
    proof = dc_backup._proof(
        n, island, sizing, bk, {"start": 24, "snapshots": 4, "hours": 4.0}, **_run()
    )
    assert proof["verdict"] == verdict
    assert [u["name"] for u in proof["gensets_out"]] == ["g2"]
    assert proof["genset_in_service_mw"] == last


def test_at_most_five_gensets_are_named():
    assert dc_backup._names(["a", "b"]) == "“a”, “b”"
    assert dc_backup._names(list("abcdefg")) == "“a”, “b”, “c”, “d”, “e” and 2 more"


@pytest.mark.live_solve
@pytest.mark.parametrize("mode", ["genset", "bess", "hybrid"])
def test_a_genset_fed_from_a_fuel_bus_is_never_a_pass(mode):
    """A Link from a fuel bus stays in the copy and would run through the
    outage: with 1 % of the strings' energy the battery row passed."""
    n, island = _site([])
    n.add("Carrier", "gas")
    n.add("Bus", "fuel", carrier="gas")
    n.add("Generator", "gas supply", bus="fuel", p_nom=100.0)
    n.add("Link", "engine", bus0="fuel", bus1="site", p_nom=50.0, efficiency=0.4)
    island["units"]["engine"] = {"kind": "genset"}
    load = np.full(24, 10.0)
    bk = _bk(mode=mode, autonomy_h=4.0, ride_through_s=0.0)
    sizing = dc_backup.size_bess(
        load, firm_genset_mw=0.0, backup=bk, redundancy="N+1", years=10
    )
    window = dc_backup.outage_window(load, np.ones(24), 4.0)
    proof = dc_backup._proof(n, island, sizing, bk, window, energy_scale=0.01, **_run())
    assert proof["verdict"] == "not_shown"
    assert proof["reason"].startswith("“engine” takes its fuel from a bus")


@pytest.mark.live_solve
@pytest.mark.parametrize("unit,gone", [(2.0, ("g1", 5.0)), (None, ("g2", 6.0))])
def test_a_candidate_goes_out_in_the_unit_it_was_sized_in(unit, gone):
    n, island = _site([5.0, 0.0])
    n.generators.loc["g2", "p_nom_extendable"] = True
    load = np.full(24, 10.0)
    bk = _bk(mode="genset", autonomy_h=4.0, ride_through_s=0.0)
    sizing = dc_backup.size_bess(
        load, firm_genset_mw=0.0, backup=bk, redundancy="N+1", years=10
    )
    proof = dc_backup._proof(
        n,
        island,
        sizing,
        bk,
        dc_backup.outage_window(load, np.ones(24), 4.0),
        candidate_mw={"g2": 6.0},
        candidate_unit_mw=unit,
        **_run(),
    )
    (out,) = proof["gensets_out"]
    assert (out["name"], out["mw"]) == gone
    assert proof["gensets_out_notes"] == (
        [] if unit else ["g2 has no unit size, so it counts as one genset."]
    )


def test_the_outage_reserve_counts_the_units_of_a_genset():
    """10 MW of load, one spare: 1 x 30 MW leaves nothing firm (10 MW x 2 h), 3 x 10 MW leave 20 MW."""
    from services.adequacy.site_peak import outage_reserve_mwh

    for unit, mwh in ((None, 20.0), (10.0, 0.0)):
        n, island = _site([30.0], unit_mw=unit, spare=1)
        n.add("StorageUnit", "bat", bus="site", p_nom=5.0, max_hours=10.0)
        island["units"]["bat"] = {"kind": "bess"}
        island["requirements"] |= {
            "ride_through_storage": ["bat"],
            "sustained_h": {"value": 2.0, "source": "assumed"},
        }
        assert outage_reserve_mwh(n, island)[0] == pytest.approx(mwh)


@pytest.mark.live_solve
def test_a_conflict_is_proved_with_the_stricter_setting():
    proof = _proof([2.0] * 6, "N+1", spare=2)
    assert proof["verdict"] == "fail"
    assert "settings for 2 spare gensets:" in proof["gensets_out_notes"][0]


def test_a_candidate_is_not_firm_and_takes_no_spare_from_the_fixed_gensets():
    n, island = _site([5.0, 4.0, 30.0], spare=1)
    n.generators.loc["g3", "p_nom_extendable"] = True
    assert firm_genset_mw(n, island)[0] == 4.0


def test_the_peak_check_and_the_outage_reserve_read_each_period_on_its_own():
    """g1 (9 MW) has retired by 2040: 9 MW are firm in 2030 (g2 and g3), 4 MW in 2040."""
    from services.adequacy.site_peak import outage_reserve_mwh, peak_check

    n, island = _staged([9.0, 5.0, 4.0], ["g1"], spare=1)
    firm = {
        row["period"]: next(f["mw"] for f in row["firm"] if f["source"] == "gensets")
        for row in peak_check(n, island)
    }
    assert firm == {"2030": 9.0, "2040": 4.0}
    n.add("StorageUnit", "bat", bus="site", p_nom=5.0, max_hours=10.0)
    island["units"]["bat"] = {"kind": "bess"}
    island["requirements"] |= {
        "ride_through_storage": ["bat"],
        "sustained_h": {"value": 2.0, "source": "assumed"},
    }
    # 10 MW of critical load for 2 h
    assert outage_reserve_mwh(n, island, year=2030)[0] == pytest.approx(2.0)
    assert outage_reserve_mwh(n, island, year=2040)[0] == pytest.approx(12.0)


def test_a_row_without_gensets_reports_no_difference_between_the_settings():
    assert _out([], "2N", spare=1).notes == ()


def _template(tier, mode, unit_mw=None):
    from project_templates import eh_templates as t
    from tests.test_dc_backup import _dc

    spec = _dc(mode).model_copy(update={"redundancy": tier})
    genset = spec.model_copy(
        update={"backup": spec.backup.model_copy(update={"mode": "genset"})}
    )
    island = copy.deepcopy(t.island_config("eh_datacenter"))  # the template's own
    if unit_mw:
        for g in ("genset_1", "genset_2", "genset_3", "genset_4"):
            island["units"][g]["unit_mw"] = {"value": unit_mw, "source": "assumed"}
    return t, spec, t.build_eh_datacenter(load_spec=genset), island


def _assess(tier, mode, monkeypatch, unit_mw=None):
    """``assess`` without its solves: its result and what each proof was asked."""
    t, spec, n, island = _template(tier, mode, unit_mw)
    asked = []

    def proof(*a, **kw):
        asked.append(kw)
        return {"verdict": "pass"}

    monkeypatch.setattr(dc_backup, "_proof", proof)
    out = dc_backup.assess(
        n,
        island,
        spec,
        years=20,
        prices=dc_backup.pack_prices(t.TEMPLATE_PACK_VERSION),
        **_run(),
    )
    return out, asked


@pytest.mark.parametrize("tier,firm", [("N", 30.0), ("N+1", 30.0), ("2N", 20.0)])
def test_every_place_that_sizes_the_strings_reads_the_same_spares(
    tier, firm, monkeypatch
):
    """Four gensets of 10 MW; the island settings ask for one spare."""
    out, _ = _assess(tier, "hybrid", monkeypatch)
    assert out["sizing"]["firm_genset_mw"] == firm
    t, spec, n, island = _template(tier, "hybrid")
    saved = dc_backup.project_bess_sizing(n, island, "eh_datacenter", spec, None, t)
    assert saved["firm_genset_mw"] == firm
    built = t.build_eh_datacenter(load_spec=spec)
    strings = [
        s for s in built.storage_units.index if s.startswith(dc_backup.STRING_PREFIX)
    ]
    assert len(strings) == saved["strings"] == out["sizing"]["strings"]


@pytest.mark.parametrize("unit_mw,unit", [(None, 10.0), (5.0, 5.0)])
def test_an_unsolved_fleet_is_sized_and_taken_out_in_one_unit(
    unit_mw, unit, monkeypatch
):
    out, asked = _assess("N+1", "genset", monkeypatch, unit_mw)
    assert out["cost"]["genset_unit_mw"] == unit
    assert asked[0]["candidate_unit_mw"] == unit


def _proof_of(n, island, tier, mode="genset", **kw):
    load = np.full(24, 10.0)
    bk = _bk(mode=mode, autonomy_h=4.0, ride_through_s=0.0)
    sizing = dc_backup.size_bess(
        load, firm_genset_mw=0.0, backup=bk, redundancy=tier, years=10
    )
    window = dc_backup.outage_window(load, np.ones(24), 4.0)
    return dc_backup._proof(n, island, sizing, bk, window, **{**_run(), **kw})


@pytest.mark.live_solve
@pytest.mark.parametrize("mw,verdict", [(12.0, "fail"), (16.0, "pass")])
def test_a_genset_that_loses_a_unit_runs_with_the_rest(mw, verdict):
    """Units of 4 MW, N+1: of 12 MW 8 are left for 10 MW of load, of 16 MW 12."""
    n, island = _site([mw], unit_mw=4.0)
    proof = _proof_of(n, island, "N+1")
    assert proof["verdict"] == verdict
    assert proof["genset_in_service_mw"] == mw - 4.0
    assert proof["window_unserved_mwh"] == pytest.approx(
        4 * max(0.0, 10.0 - (mw - 4.0)), abs=1e-3
    )


@pytest.mark.live_solve
def test_a_solved_candidate_that_loses_a_unit_runs_with_the_rest():
    """Solved at 20 MW with units of 15 MW: 5 MW are left, 5 MW short for 4 h."""
    n, island = _site([20.0], unit_mw=15.0)
    n.generators.loc["g1", ["p_nom_extendable", "p_nom_min", "p_nom_max"]] = (
        True,
        20.0,
        20.0,
    )
    n.generators.loc["g1", "capital_cost"] = 1.0
    status, _ = n.optimize(solver_name="highs")
    assert status == "ok" and n.generators.at["g1", "p_nom_opt"] == pytest.approx(20.0)
    n.model.solver_model = None  # a copy refuses it
    proof = _proof_of(n, island, "N+1")
    assert proof["verdict"] == "fail"
    assert proof["window_unserved_mwh"] == pytest.approx(20.0, abs=1e-3)


@pytest.mark.live_solve
@pytest.mark.parametrize("mode", ["genset", "bess", "hybrid"])
@pytest.mark.parametrize("carrier", ["gas", "", "nuclear"])
def test_a_plant_the_island_settings_do_not_list_is_never_a_pass(mode, carrier):
    """A turbine candidate stays in the copy and would carry the outage."""
    n, island = _site([12.0])
    n.add("Carrier", carrier or "none")
    n.add("Generator", "turbine", bus="site", p_nom=100.0, carrier=carrier)
    proof = _proof_of(n, island, "N", mode, energy_scale=0.01)
    assert proof["verdict"] == "not_shown"
    assert proof["reason"] == (
        "“turbine” can run through the outage, but the island settings do not list it as a genset, "
        "so this test does not count it. If it is a backup genset, add it to the project's "
        "island_config.json: under “units”, with “kind”: “genset”."
    )


@pytest.mark.parametrize(
    "change",
    [
        {"p_nom": 0.0},
        {"p_nom": 0.0, "p_nom_extendable": True},
        {"active": False},
        {"carrier": "solar"},
        {"carrier": "onwind"},
        {"carrier": "ror"},
        {"bus": "grid"},
        {"bus": "fuel"},
        {
            "bus": "heat"
        },  # joined to the site by the electric heater, and still no power
        {"name": "__voll_crit"},
        {"carrier": "load_shedding"},
    ],
)
def test_what_cannot_carry_the_outage_uncounted_is_not_named(change):
    n, island = _site([12.0])
    n.links["eh_role"] = ""  # the import is found by its carrier too
    n.links["carrier"] = "AC"
    n.add("Bus", "fuel", carrier="gas")
    n.add("Bus", "heat", carrier="heat")
    n.add("Link", "heater", bus0="site", bus1="heat", p_nom=5.0)
    n.add(
        "Generator",
        **{"name": "x", "bus": "site", "p_nom": 100.0, "carrier": "gas", **change},
    )
    assert dc_backup.uncounted_plants(n, island, "ALL") == []


def test_a_link_that_burns_a_networks_fuel_is_named_listed_or_not():
    n, island = _site([])
    n.add("Bus", "fuel", carrier="gas")
    n.add("Bus", "it", carrier="AC")
    n.add("Link", "engine", bus0="fuel", bus1="site", p_nom=50.0, efficiency=0.4)
    n.add("Link", "idle", bus0="fuel", bus1="site", p_nom=0.0, efficiency=0.4)
    n.add("Link", "transformer", bus0="site", bus1="it", p_nom=50.0)
    n.add("Bus", "heat", carrier="heat")
    n.add("Link", "boiler", bus0="fuel", bus1="heat", p_nom=50.0)
    n.add("Link", "new", bus0="fuel", bus1="site", p_nom_extendable=True)
    assert dc_backup.link_gensets(n, island, "ALL") == ["engine"]
    n.links["p_nom_opt"] = n.links.p_nom.where(n.links.index != "new", 30.0)
    n._objective = 0.0  # a solved plan: its sizes are the ones that run
    assert dc_backup.link_gensets(n, island, "ALL") == ["engine", "new"]


@pytest.mark.parametrize("ends", [("site", "yard"), ("yard", "site")])
@pytest.mark.parametrize("branch", ["Line", "Link"])
def test_a_plant_one_branch_away_from_the_load_is_named(branch, ends):
    n, island = _site([12.0])
    n.add("Bus", "yard", carrier="AC")
    kw = {"s_nom": 50.0, "x": 0.1} if branch == "Line" else {"p_nom": 50.0}
    n.add(branch, "feeder", bus0=ends[0], bus1=ends[1], **kw)
    n.add("Generator", "turbine", bus="yard", p_nom=100.0, carrier="gas")
    assert dc_backup.uncounted_plants(n, island, "ALL") == ["turbine"]


def test_a_plant_counts_in_the_period_it_stands_in():
    n, island = _staged([12.0])
    n.add("Bus", "fuel", carrier="gas")
    n.add("Generator", "turbine", bus="site", p_nom=100.0, carrier="gas")
    n.add("Link", "engine", bus0="fuel", bus1="site", p_nom=50.0, efficiency=0.4)
    n.generators.loc["turbine", "build_year"] = 2040
    n.links.loc["engine", "build_year"] = 2040
    for period, turbine, engine in ((2030, [], []), (2040, ["turbine"], ["engine"])):
        assert dc_backup.uncounted_plants(n, island, period) == turbine
        assert dc_backup.link_gensets(n, island, period) == engine


@pytest.mark.parametrize(
    "change,named",
    [
        ({}, ["chp"]),
        ({"active": False}, []),
        ({"efficiency2": 0.0}, []),
        ({"efficiency2": 0.0, "bus1": "site"}, ["chp"]),
    ],
)
def test_every_output_of_an_engine_is_read(change, named):
    """Fuel to heat first, and power on the second output."""
    n, island = _site([])
    n.add("Bus", "fuel", carrier="gas")
    n.add("Bus", "heat", carrier="heat")
    ports = {"bus0": "fuel", "bus1": "heat", "bus2": "site"}
    n.add(
        "Link",
        "chp",
        **{**ports, "p_nom": 50.0, "efficiency": 0.5, "efficiency2": 0.4, **change},
    )
    assert dc_backup.link_gensets(n, island, "ALL") == named


def test_an_efficiency_that_changes_over_time_is_read_too():
    n, island = _site([])
    n.add("Bus", "fuel", carrier="gas")
    n.add("Link", "engine", bus0="fuel", bus1="site", p_nom=50.0, efficiency=0.0)
    n.links_t.efficiency["engine"] = 0.4
    assert dc_backup.link_gensets(n, island, "ALL") == ["engine"]


def test_the_cold_store_of_the_cooling_plant_is_no_genset():
    from services import dc_cooling_plant
    from tests.test_dc_cooling_plant import T, _build, _spec

    n = _build(_spec(cooling={"storage_mwh_th": 20.0}))
    assert dc_cooling_plant.DISCHARGE in n.links.index
    island = T.ISLAND_CONFIG["eh_datacenter"]
    assert dc_backup.link_gensets(n, island, "ALL") == []


def test_a_site_without_an_import_link_reads_that_reason_first():
    """Connected by a line: the grid's own supply is no missing genset."""
    n, island = _site([12.0])
    n.remove("Link", list(n.links.index))
    n.add("Line", "tie", bus0="grid", bus1="site", s_nom=50.0, x=0.1)
    proof = _proof_of(n, island, "N")
    assert proof["verdict"] == "not_shown"
    assert (
        proof["reason"] == "the network has no grid import link to cut for the outage"
    )


def test_a_switched_off_critical_load_and_a_spare_count_together(monkeypatch):
    """Both rules at once: the strings are sized for the critical loads that are on, beside the gensets
    less the spares of the tier, at the assessment and in the saved project."""
    t, spec, n, island = _template("2N", "hybrid")
    off = dc_backup.critical_loads(island)
    n.add("Load", "second_hall", bus=n.loads.at[off[0], "bus"], p_set=25.0)
    island["units"]["second_hall"] = copy.deepcopy(island["units"][off[0]])
    n.loads.loc[off, "active"] = False
    monkeypatch.setattr(dc_backup, "_proof", lambda *a, **kw: {"verdict": "pass"})
    prices = dc_backup.pack_prices(t.TEMPLATE_PACK_VERSION)
    assessed = dc_backup.assess(n, island, spec, years=20, prices=prices, **_run())
    saved = dc_backup.project_bess_sizing(n, island, "eh_datacenter", spec, None, t)
    for sizing in (assessed["sizing"], saved):
        assert sizing["critical_peak_mw"] == pytest.approx(25.0)
        assert sizing["firm_genset_mw"] == 20.0
        assert any(all(x in note for x in off) for note in sizing["notes"])
