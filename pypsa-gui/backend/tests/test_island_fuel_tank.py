# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""FUEL-TANK-1 (owner): the site's fuel tank as an input, for gensets drawn as Generators. 10 MW of critical
load for 24 h at 40 % need 600 MWh of fuel, as in ``test_island_fuel``."""

from __future__ import annotations

import pytest

from services.adequacy import fuel_source as FS
from services.adequacy import island_survival as S
from services.solver import island as I
from tests.test_island_fuel import _BESS, _genset, _sidecar_of
from tests.test_island_fuel import _net as _link_net
from tests.test_island_fuel import _survival as _solved


def _net(*gensets, load=10.0, hours=48):
    """``gensets``: ``(name, carrier, MW, efficiency)``, drawn as Generators."""
    n = _link_net(eta=(), load=load, hours=hours)
    n.remove("Bus", "fuel")
    for name, carrier, mw, eta in gensets:
        n.add(
            "Generator",
            name,
            bus="hub",
            carrier=carrier,
            p_nom=mw,
            efficiency=eta,
            marginal_cost=200.0,
        )
    return n


D = ("g0", "diesel", 12.0, 0.4)


def _island(n, gensets=None, k=0, holds=False, tank_source="datasheet", **values):
    gensets = gensets or [
        x
        for x in (*n.generators.index, *n.links.index)
        if x.startswith("g") and x != "grid"
    ]
    units = {g: _genset() for g in gensets}
    units |= {"crit": {"kind": "load", "critical": True}, "bess": dict(_BESS)}
    island = _sidecar_of(
        units=units,
        k=k,
        scenarios=("seamless",),
        rocof=1e6,
        qss=1e6,
        sustained_h=1.0,
        bridge_s=1.0,
        fuel_h=24.0,
        rt=("bess",),
    )
    req = island["requirements"]
    req["fuel_pipeline_holds"] = holds
    req["values"].update(values)
    if "fuel_tank_mwh" in values:
        req["sources"]["fuel_tank_mwh"] = tank_source
    return island


def _facts(n, **kw):
    out = _solved(n, _island(n, **kw))
    return out, {"fuel": out["fuel"]}


# ── where the fuel comes from, and how much is burnt ───────────────────────


@pytest.mark.parametrize(
    "carrier, source",
    [
        ("gas", FS.PIPELINE),
        ("OCGT", FS.PIPELINE),
        (" Diesel ", FS.TANK),
        ("HVO", FS.TANK),
        ("biogas", None),
        ("hydrogen", None),
        ("", None),
    ],
)
def test_the_carrier_says_where_the_fuel_comes_from(carrier, source):
    assert FS.source_of(carrier) == source


@pytest.mark.parametrize(
    "eta, found",
    [
        (0.4, (0.4, False)),
        (1.0, (1 / 2.8, True)),
        (0.0, (1 / 2.8, True)),
        (1.2, (1 / 2.8, True)),
        (float("nan"), (1 / 2.8, True)),
    ],
)
def test_an_efficiency_of_one_was_never_entered(eta, found):
    n = _net(("g0", "diesel", 12.0, eta))
    assert FS.efficiency_of(n, "g0") == (pytest.approx(found[0]), found[1])


def test_an_efficiency_over_time_counts_at_its_lowest():
    n = _net(D)
    n.generators_t.efficiency["g0"] = [0.38, *[0.42] * 47]
    assert FS.efficiency_of(n, "g0") == (pytest.approx(0.38), False)


# ── the tank of the user ───────────────────────────────────────────────────


@pytest.mark.live_solve
@pytest.mark.parametrize(
    "tank, state, lasts", [(600.0, S.SURVIVES, None), (60.0, S.FAILS, 2.4)]
)
def test_an_entered_tank_passes_or_fails_like_a_drawn_one(tank, state, lasts):
    out, facts = _facts(_net(D), fuel_tank_mwh=tank)
    drawn = _link_net({"e_nom": tank})
    twin = _solved(drawn, _island(drawn))
    assert out["state"] == twin["state"] == state, out["reason"]
    assert out["fuel"]["status"] == twin["fuel"]["status"]
    [mine], [theirs] = out["fuel"]["buses"].values(), twin["fuel"]["buses"].values()
    assert mine["need_mwh"] == pytest.approx(theirs["need_mwh"]) == pytest.approx(600)
    assert out["fuel"].get("lasts_h") == (lasts and pytest.approx(lasts))
    assert I.fuel_if_assumed(facts) is None
    if lasts:
        said = I.fuel_shortfall(facts)
        assert "lasts 2.4 h of the 24 h asked for" in said
        assert "the site's fuel tank holds 60 MWh and 600 MWh are needed" in said


@pytest.mark.live_solve
def test_one_tank_serves_every_diesel_and_the_spare_one_counts():
    gensets = [(f"g{i}", "diesel", 6.0, 0.4) for i in range(3)]
    out, _ = _facts(_net(*gensets), k=1, fuel_tank_mwh=600.0)
    assert out["state"] == S.SURVIVES and out["fuel"]["status"] == "row", out["reason"]
    out, facts = _facts(_net(*gensets[:2]), k=1, fuel_tank_mwh=6000.0)
    assert out["fuel"]["status"] == "fail" and out["fuel"]["gensets_short"]


@pytest.mark.live_solve
def test_an_efficiency_nobody_entered_is_named_with_the_answer():
    n = _net(("g0", "diesel", 12.0, 1.0))
    out, facts = _facts(n, fuel_tank_mwh=600.0)
    assert out["state"] == S.FAILS  # 240 MWh x 2.8 = 672 MWh
    [tank] = out["fuel"]["buses"].values()
    assert tank["need_mwh"] == pytest.approx(672.0)
    assert "rests on an assumed efficiency for “G0”" in I.fuel_shortfall(facts)
    out, facts = _facts(n, fuel_tank_mwh=680.0)
    assert out["fuel"]["status"] == "row"
    assert "No efficiency is entered for “G0”: 36 % is assumed" in I.fuel_notes(facts)


# ── a size nobody checked ──────────────────────────────────────────────────


@pytest.mark.live_solve
def test_an_assumed_size_is_never_a_plain_pass_and_never_a_plain_miss():
    out, facts = _facts(_net(D), fuel_tank_mwh=600.0, tank_source="assumed")
    assert out["fuel"]["status"] == "not checked" and out["state"] == S.SURVIVES
    said = I.fuel_if_assumed(facts)
    assert said.startswith("Reached, if the tank holds 600 MWh (assumed). ")
    assert said.endswith("Enter your tank's size to check it.")
    out, facts = _facts(_net(D), fuel_tank_mwh=60.0, tank_source="assumed")
    assert out["fuel"]["status"] == "not checked" and out["state"] == S.SURVIVES
    assert I.fuel_shortfall(facts) is None
    assert I.fuel_if_assumed(facts) == (
        "Missed, if the tank holds 60 MWh (assumed). It lasts 2.4 h of the 24 h asked for; 600 MWh are needed. "
        "Enter your tank's size to check it."
    )


@pytest.mark.live_solve
def test_a_site_that_fails_with_any_tank_fails_beside_an_assumed_one():
    """The gensets of 6 MW cannot carry 10 MW, whatever the tank holds."""
    out, _ = _facts(
        _net(("g0", "diesel", 6.0, 0.4)), fuel_tank_mwh=60.0, tank_source="assumed"
    )
    assert out["fuel"]["status"] == "fail"


# ── other fuels ────────────────────────────────────────────────────────────


@pytest.mark.live_solve
def test_gas_comes_by_pipeline_and_passes_only_when_that_is_said_to_hold():
    gas = ("g0", "gas", 12.0, 0.4)
    for values in ({}, {"fuel_tank_mwh": 6000.0}):  # a tank does not change it
        out, facts = _facts(_net(gas), **values)
        assert out["state"] == S.SURVIVES  # as before: the fuel is its own line
        assert out["fuel"]["status"] == "not checked"
        why = I.fuel_not_held(facts)
        assert why.startswith("the generators run on gas, which is assumed to come by")
        assert ("Not used. Your generators run on gas" in why) is bool(values)
        out, facts = _facts(_net(gas), holds=True, **values)
        assert out["fuel"]["status"] == "row"
        assert "The pipeline is taken to hold" in I.fuel_notes(facts)
        assert ("Fuel tank on site: Not used. " in I.fuel_notes(facts)) is bool(values)


@pytest.mark.live_solve
def test_beside_gas_engines_the_tank_counts_for_the_diesels_only():
    n = _net(("g_gas", "gas", 12.0, 0.4), ("g_oil", "diesel", 6.0, 0.4))
    out, facts = _facts(n, fuel_tank_mwh=6000.0)
    assert out["fuel"]["status"] == "not checked"  # the diesels carry 6 of 10 MW
    assert "run on gas" in I.fuel_not_held(facts)
    assert "Serves “G oil” only. “G gas” runs on gas" in I.fuel_notes(facts)
    # Diesels that carry the load alone need no pipeline.
    n = _net(("g_gas", "gas", 12.0, 0.4), ("g_oil", "diesel", 12.0, 0.4))
    out, _ = _facts(n, fuel_tank_mwh=600.0)
    assert out["fuel"]["status"] == "row"


@pytest.mark.live_solve
@pytest.mark.parametrize(
    "carrier, said",
    [
        ("biogas", "where the fuel of “G0” comes from is not known from the carrier"),
        ("diesel", "the size of the fuel tank for “G0” is not entered. Enter it as"),
    ],
)
def test_without_a_known_fuel_or_a_size_nothing_is_checked(carrier, said):
    out, facts = _facts(_net(("g0", carrier, 12.0, 0.4)))
    assert out["state"] == S.SURVIVES and out["fuel"]["status"] == "not checked"
    assert said in I.fuel_not_held(facts)
    assert out["fuel"]["reason"] == "the gensets have no fuel bus"


@pytest.mark.live_solve
def test_a_link_keeps_its_own_store_beside_the_tank():
    n = _link_net({"e_nom": 300.0}, mw=5.0)
    n.add("Generator", "g_oil", bus="hub", carrier="diesel", p_nom=5.0, efficiency=0.4)
    out, facts = _facts(n, fuel_tank_mwh=300.0)
    assert out["fuel"]["status"] == "row", out["fuel"]
    assert "“G0” burns what is stored on the fuel bus" in I.fuel_notes(facts)
    for link, tank in ((300.0, 299.0), (299.0, 300.0)):
        n.stores.loc["tank0", "e_nom"] = link
        out, _ = _facts(n, fuel_tank_mwh=tank)
        assert out["fuel"]["status"] == "fail"


def _oil_beside_a_drawn_store(mwh, supply=None):
    """12 MW on the fuel bus with ``mwh`` in its Store, and 12 MW of diesels on the site's tank."""
    n = _link_net({"e_nom": mwh}, mw=12.0, supply=supply)
    n.add("Generator", "g_oil", bus="hub", carrier="diesel", p_nom=12.0, efficiency=0.4)
    return n


@pytest.mark.live_solve
def test_an_assumed_tank_nobody_needs_leaves_the_pass_as_it_is():
    out, facts = _facts(
        _oil_beside_a_drawn_store(700.0), fuel_tank_mwh=60.0, tank_source="assumed"
    )
    assert out["fuel"]["status"] == "row", out["fuel"]
    assert I.fuel_if_assumed(facts) is None


@pytest.mark.live_solve
def test_a_missing_size_is_named_where_a_drawn_store_would_pass():
    out, facts = _facts(_oil_beside_a_drawn_store(700.0))
    assert out["fuel"]["status"] == "row"
    assert "the size of the fuel tank for “G oil” is not entered" in I.fuel_not_held(
        facts
    )


@pytest.mark.live_solve
@pytest.mark.parametrize("stored, status", [(48.0, "not checked"), (47.0, "fail")])
def test_a_burner_that_empties_its_own_store_fails_beside_an_assumed_tank(
    stored, status
):
    """2 MW for 24 h come from the fuel bus: 48 MWh, which the site's tank cannot give."""
    n = _oil_beside_a_drawn_store(stored, supply=50.0)
    n.add("Load", "burner", bus="fuel", p_set=2.0)
    island = _island(n, fuel_tank_mwh=60.0, tank_source="assumed")
    island["units"]["burner"] = {"kind": "load", "critical": True}
    assert _solved(n, island)["fuel"]["status"] == status


@pytest.mark.live_solve
def test_a_tank_that_is_sized_leaves_the_entered_one_as_it_is():
    """The Link's Store is sized to what the entered tank does not hold: 600 - 200 MWh."""
    n = _link_net({"e_nom_extendable": True, "capital_cost": 1.0}, mw=12.0)
    n.add(
        "Generator",
        "g_oil",
        bus="hub",
        carrier="diesel",
        p_nom=12.0,
        efficiency=0.4,
        marginal_cost=200.0,
    )
    island = _island(n, fuel_tank_mwh=200.0)
    assert n.optimize(
        solver_name="highs", extra_functionality=I.island_extra_functionality(island)
    ) == ("ok", "optimal")
    assert n.stores.at["tank0", "e_nom_opt"] == pytest.approx(400.0, rel=1e-5)


def _sized_store_beside(carrier=None, supply=None):
    """12 MW on a fuel bus whose Store the plan may size, beside 12 MW of ``carrier`` as a Generator or, with
    ``supply``, on a second fuel bus with a drawn pipeline."""
    n = _link_net({"e_nom_extendable": True, "capital_cost": 1e4}, mw=12.0)
    if carrier:
        n.add(
            "Generator",
            "g_x",
            bus="hub",
            carrier=carrier,
            p_nom=12.0,
            efficiency=0.4,
            marginal_cost=200.0,
        )
    if supply:
        n.add("Bus", "pipe", carrier="gas")
        n.add("Generator", "well", bus="pipe", carrier="gas", p_nom=supply)
        n.add(
            "Link",
            "g_x",
            bus0="pipe",
            bus1="hub",
            p_nom=12.0 / 0.4,
            efficiency=0.4,
            marginal_cost=200.0,
        )
    return n


@pytest.mark.live_solve
@pytest.mark.parametrize(
    "beside, said, built",
    [
        (
            {"carrier": "diesel"},
            {"fuel_tank_mwh": 900.0, "tank_source": "assumed"},
            600.0,
        ),
        (
            {"carrier": "diesel"},
            {"fuel_tank_mwh": 200.0, "tank_source": "assumed"},
            600.0,
        ),
        ({"carrier": "diesel"}, {"fuel_tank_mwh": 900.0}, 0.0),
        ({"carrier": "gas"}, {}, 600.0),
        ({"carrier": "gas"}, {"holds": True}, 0.0),
        ({"supply": 50.0}, {}, 600.0),
        ({"supply": 50.0}, {"holds": True}, 0.0),
    ],
)
def test_a_tank_the_plan_sizes_leans_on_no_fuel_that_is_only_assumed(
    beside, said, built
):
    """600 MWh are needed; what nobody stated gives none of it, and the pass is true (second pass on #3352)."""
    from types import SimpleNamespace

    from services.adequacy import grid_readiness as G  # noqa: N812

    n = _sized_store_beside(**beside)
    island = _island(n, **said)
    solve = lambda x, extra: x.optimize(solver_name="highs", extra_functionality=extra)  # noqa: E731
    # As a user does: the project's own solve, then the island study on it.
    assert solve(n, I.island_extra_functionality(island)) == ("ok", "optimal")
    assert n.stores.at["tank0", "e_nom_opt"] == pytest.approx(built, rel=1e-5, abs=1e-3)
    n.model.solver_model = None  # a solved project is read from its file, without one
    variant = I.island_study(n, island, solve=solve)["variants"]["seamless"]
    island["requirements"]["sources"]["fuel_autonomy_h"] = "datasheet"
    row = G._fuel_row(SimpleNamespace(island=island), [variant], None, {})
    assert row["verdict"] == "pass", (row["note"], variant["facts"]["fuel"])
    assert ("Not counted, because it is only assumed" in row["note"]) is bool(built)


@pytest.mark.live_solve
def test_two_assumed_supplies_that_could_each_carry_the_load_are_no_pass():
    """Gas engines or the assumed tank: either would do, but nobody stated any of them."""
    n = _net(("g_gas", "gas", 12.0, 0.4), ("g_oil", "diesel", 12.0, 0.4))
    out, facts = _facts(n, fuel_tank_mwh=900.0, tank_source="assumed")
    assert out["fuel"]["status"] == "not checked"
    assert "if the tank holds 900 MWh (assumed)" in I.fuel_if_assumed(facts)


def _sized_genset(carrier="diesel", p_nom_max=50.0):
    """A genset the plan may size, beside a battery that carries the ride-through: only the fuel rows ask for it.
    Its 120 MWh give 5 of the 10 MW for the 24 h."""
    n = _net(("g0", carrier, 0.0, 0.4))
    n.storage_units.loc["bess", "max_hours"] = 2.0
    n.generators.loc["g0", ["p_nom_extendable", "capital_cost"]] = [True, 1.0]
    n.generators.loc["g0", "p_nom_max"] = p_nom_max
    return n


def _planned(n, island):
    island["units"]["g0"]["values"]["unit_mw"] = 5.0
    extra = I.island_extra_functionality(island)
    assert n.optimize(solver_name="highs", extra_functionality=extra) == (
        "ok",
        "optimal",
    )
    return n, n._island_facts["fuel"]


@pytest.mark.live_solve
@pytest.mark.parametrize(
    "carrier, said, status, reads, built",
    [
        ("diesel", {"fuel_tank_mwh": 600.0}, "row", None, 10.0),
        (
            "diesel",
            {"fuel_tank_mwh": 700.0, "tank_source": "assumed"},
            "not checked",
            "Reached, if",
            10.0,
        ),
        # Fuel without a limit: the battery counts, as in the ride-through (GK A2).
        (
            "diesel",
            {"fuel_tank_mwh": 60.0, "tank_source": "assumed"},
            "not checked",
            "Missed, if the tank holds 60 MWh (assumed). It lasts 2.4 h",
            5.0,
        ),
        ("gas", {"holds": True}, "row", None, 5.0),
        # Nobody said that the pipeline holds: not checked, and the plan is the same.
        ("gas", {}, "not checked", None, 5.0),
    ],
)
def test_the_gensets_are_sized_for_the_load_whatever_their_fuel(
    carrier, said, status, reads, built
):
    n = _sized_genset(carrier)
    n, fuel = _planned(n, _island(n, **said))
    assert n.generators.at["g0", "p_nom_opt"] == pytest.approx(built, abs=1e-2)
    assert (I.fuel_if_assumed({"fuel": fuel}) or "").startswith(reads or "")
    assert fuel["status"] == status


@pytest.mark.live_solve
@pytest.mark.parametrize("gas_mw, missed", [(12.0, False), (5.0, True)])
def test_a_small_assumed_tank_beside_a_pipeline_nobody_confirmed(gas_mw, missed):
    """GK A2: missed only where the site fails with the pipeline holding too; the diesel then has 5 MW to carry."""
    n = _net(("g_gas", "gas", gas_mw, 0.4), ("g_oil", "diesel", 12.0, 0.4))
    out, facts = _facts(n, fuel_tank_mwh=60.0, tank_source="assumed")
    assert out["fuel"]["status"] == "not checked"
    assert I.fuel_shortfall(facts) is None
    said = I.fuel_if_assumed(facts)
    if missed:
        assert said.startswith(
            "Missed, if the tank holds 60 MWh (assumed). It lasts 4.8 h"
        )
        assert "; 300 MWh are needed" in said
    else:
        assert said is None and I.fuel_not_held(facts) == out["fuel"]["why"]


@pytest.mark.live_solve
@pytest.mark.parametrize(
    "tank, most, reads", [(200.0, 450.0, "Reached, if"), (100.0, 450.0, "Missed, if")]
)
def test_an_assumed_tank_beside_a_store_with_a_largest_size(tank, most, reads):
    """600 MWh are needed and the store gives at most ``most``: with 200 more it lasts, with 100 more it does not."""
    n = _sized_store_beside("diesel")
    n.stores.loc["tank0", "e_nom_max"] = most
    extra = I.island_extra_functionality(
        _island(n, fuel_tank_mwh=tank, tank_source="assumed")
    )
    assert n.optimize(solver_name="highs", extra_functionality=extra) == (
        "ok",
        "optimal",
    )
    said = I.fuel_if_assumed({"fuel": n._island_facts["fuel"]})
    assert said.startswith(reads), said
    assert ("; 150 MWh are needed" in said) is (reads == "Missed, if")
    # 450 + 100 MWh of the 600 last 22 of the 24 h.
    assert ("lasts 22 h of the 24 h" in said) is (reads == "Missed, if")


def test_a_damaged_record_of_the_tank_is_not_read():
    good = {"status": "not checked", "why": "x", "tank": {"mwh": 6.0, "holds": True}}
    assert I._fuel_readable(good)
    for bad in (
        {"why": 3},
        {"unfed_why": []},
        {"tank": {"mwh": "6"}},
        {"tank": 1},
        {"eta_assumed": "g"},
    ):
        assert not I._fuel_readable({**good, **bad}), bad


def test_the_words_of_the_field():
    gas, oil = ("g_gas", "gas", 5.0, 0.4), ("g_oil", "diesel", 5.0, 0.4)
    bio = ("g_bio", "biogas", 5.0, 0.4)

    def words(*units):
        return FS.tank_words(_net(*units), [u[0] for u in units])

    assert words(oil) is None
    assert (
        words(gas)
        == "Not used. Your generators run on gas, which counts as a supply line."
    )
    assert words(gas, oil) == (
        "Serves “G oil” only. “G gas” runs on gas, which counts as a supply line."
    )
    assert words(bio).startswith("Not used. Where the fuel of “G bio” comes from")
    n = _link_net()
    n.add("Generator", "g_gas", bus="hub", carrier="gas", p_nom=5.0)
    assert FS.tank_words(n, ["g0", "g_gas"]) == (
        "Not used. “G gas” runs on gas, which counts as a supply line. "
        "“G0” burns what is stored on the fuel bus in the model."
    )


# ── the field, the templates and the checklist ─────────────────────────────


def test_the_page_converts_diesel_with_the_same_figure():
    from pathlib import Path

    words = (
        Path(__file__).parents[2] / "frontend/src/pages/islandWords.ts"
    ).read_text()
    assert f"DIESEL_MWH_PER_M3 = {FS.DIESEL_MWH_PER_M3:g}\n" in words
    assert I.TANK_FIELD in words


@pytest.mark.parametrize("template", ["eh_microgrid", "eh_microgrid_staged"])
def test_a_microgrids_tank_covers_its_hardest_three_days(template):
    """By hand from the network: demand less the sun and wind that stand today, every 72 h window of a week that
    repeats, at the assumed 1 / 2.8."""
    import json
    from pathlib import Path

    from project_templates import eh_templates as T

    n = T.BUILDERS[template]()
    left = n.loads_t.p_set["residential"] + n.loads_t.p_set["hospital_load"] / float(
        n.links.at["hospital_feeder", "efficiency"]
    )
    pu = n.generators_t.p_max_pu
    left = (left - 12.0 * pu["pv_plant"] - 6.0 * pu["wind_turbines"]).clip(lower=0.0)
    left = left.to_numpy()
    weeks = [left[i : i + 168] for i in range(0, len(left), 168)]
    most = max(sum((w.tolist() * 2)[i : i + 72]) for w in weeks for i in range(168))
    tank = T.ISLAND_CONFIG[template]["requirements"]["fuel_tank_mwh"]
    assert tank["source"] == "assumed"
    assert most * 2.8 <= tank["value"] < most * 2.8 + 10.0
    saved = json.loads(
        (Path(T.__file__).parent / template / "island_config.json").read_text()
    )
    assert saved["requirements"]["fuel_tank_mwh"] == tank


def test_entered_years_get_a_tank_for_their_own_load():
    from project_templates import eh_templates as T

    native = T.NATIVE_PLANNING["eh_microgrid_staged"]
    same = T._PLANNED_ISLAND["eh_microgrid_staged"](native)
    assert same["requirements"]["fuel_tank_mwh"]["value"] == 920.0


def test_the_templates_with_gas_engines_get_no_tank():
    from project_templates import eh_templates as T

    for template, config in T.ISLAND_CONFIG.items():
        assert ("fuel_tank_mwh" in config["requirements"]) is template.startswith(
            "eh_microgrid"
        ), template


@pytest.mark.live_solve
def test_the_checklist_and_the_report_never_read_an_assumed_tank_as_a_pass():
    from types import SimpleNamespace

    from services.adequacy import grid_readiness as G  # noqa: N812
    from services.campus_island_report import _outcome

    def row(**kw):
        n = _net(D)
        _, facts = _facts(n, **kw)
        variant = {"status": "ok", "condition": "optimal", "facts": facts}
        inp = SimpleNamespace(island=_island(n))
        inp.island["requirements"]["sources"]["fuel_autonomy_h"] = "datasheet"
        return G._fuel_row(inp, [variant], None, {}), _outcome(variant)

    found, (status, reason) = row(fuel_tank_mwh=600.0, tank_source="assumed")
    assert found["verdict"] == "unknown" and found["assumed"]
    assert found["note"].startswith("Reached, if the tank holds 600 MWh (assumed)")
    assert reason.startswith("Reached, if the tank holds 600 MWh (assumed)")
    assert status == "ok"
    found, (status, reason) = row(fuel_tank_mwh=60.0, tank_source="assumed")
    assert status == "Fuel too small, if the tank holds 60 MWh (assumed)"
    assert reason.startswith("Missed, if the tank holds 60 MWh (assumed)")
    assert found["verdict"] == "unknown"
    assert found["note"].startswith("Missed, if the tank holds 60 MWh (assumed)")
    found, (status, reason) = row(fuel_tank_mwh=600.0)
    assert found["verdict"] == "pass" and reason is None and not found["assumed"]
    found, (status, _) = row(fuel_tank_mwh=60.0)
    assert found["verdict"] == "fail" and status == "Fuel too small"
    found, (_, reason) = row()
    assert found["verdict"] == "unknown"
    assert "Enter it as “Fuel tank on site (MWh)”" in found["note"]
    assert reason.startswith("The fuel is not checked: the size of the fuel tank")


@pytest.mark.live_solve
def test_the_run_has_no_evidence_from_an_assumed_tank(monkeypatch):
    from services import run_gates as R  # noqa: N812

    def said(**kw):
        out, _ = _facts(_net(D), **kw)
        monkeypatch.setattr(R, "_mg_check", lambda env: {"result": out})
        return R._mg_fuel(None)

    found = said(fuel_tank_mwh=600.0, tank_source="assumed")
    assert isinstance(found, R.NoEvidence)
    assert "Reached, if the tank holds 600 MWh (assumed)" in str(vars(found))
    found = said(fuel_tank_mwh=60.0, tank_source="assumed")
    assert isinstance(found, R.NoEvidence)
    assert "Missed, if the tank holds 60 MWh (assumed)" in str(vars(found))
    assert not isinstance(said(fuel_tank_mwh=600.0), R.NoEvidence)


@pytest.mark.live_solve
def test_an_assumed_tank_counts_where_the_spare_genset_is_the_one_on_it():
    """With the genset of the sized store out, only the assumed tank is left: the answer rests on it."""
    n = _sized_store_beside("diesel")
    island = _island(n, fuel_tank_mwh=900.0, tank_source="assumed", k=1)
    extra = I.island_extra_functionality(island)
    assert n.optimize(solver_name="highs", extra_functionality=extra) == (
        "ok",
        "optimal",
    )
    said = I.fuel_if_assumed({"fuel": n._island_facts["fuel"]})
    assert said and said.startswith("Reached, if the tank holds 900 MWh (assumed)")


@pytest.mark.live_solve
def test_a_site_that_needs_only_the_pipeline_names_no_tank():
    """The diesel's assumed 60 MWh neither help nor harm: the pipeline is what nobody stated."""
    n = _net(("g0", "diesel", 12.0, 0.4), ("g1", "gas", 12.0, 0.4))
    _, facts = _facts(n, fuel_tank_mwh=60.0, tank_source="assumed")
    assert facts["fuel"]["status"] == "not checked"
    assert facts["fuel"]["buses"][I.SITE_PIPELINE]["status"] == "pipeline"
    assert I.fuel_if_assumed(facts) is None


# ── fuel without a limit: the power is the ride-through's question (GK A2) ──


def _short_of_power(mwh, hours=24.0, sustained=1.0, days=2):
    """Two gas engines of 10 MW, one of them out; 9 MW of load, 10.7 MW in 4 h of each day; 0.7 MW of battery."""
    n = _net(
        ("g0", "gas", 10.0, 0.4), ("g1", "gas", 10.0, 0.4), load=9.0, hours=24 * days
    )
    n.loads_t.p_set["crit"] = 9.0
    n.loads_t.p_set.loc[n.snapshots.hour.isin([8, 9, 17, 18]), "crit"] = 10.7
    n.storage_units.loc["bess", ["p_nom", "max_hours"]] = [0.7, mwh / 0.7]
    island = _island(n, k=1, fuel_autonomy_h=hours, sustained_h=sustained)
    island["requirements"]["scenarios"] = ["planned"]
    return n, island


@pytest.mark.live_solve
@pytest.mark.parametrize(
    "mwh, hours, sustained, days, holds",
    [
        (2.81, 24.0, 24.0, 2, True),
        (2.79, 24.0, 24.0, 2, False),
        # The ride-through asks for less than the fuel does.
        (2.81, 24.0, 1.0, 2, True),
        (2.79, 24.0, 1.0, 2, False),
        (5.61, 48.0, 24.0, 2, True),
        (5.59, 48.0, 24.0, 2, False),
        (2.81, 48.0, 24.0, 2, False),
        # An outage longer than the days the plan knows sees them again.
        (5.61, 48.0, 24.0, 1, True),
        (5.59, 48.0, 24.0, 1, False),
        # From 8 h on, three of the hours and half of the fourth: 2.45 MWh.
        (2.46, 10.5, 1.0, 2, True),
        (2.44, 10.5, 1.0, 2, False),
    ],
)
def test_the_batteries_carry_what_the_engines_do_not(
    mwh, hours, sustained, days, holds
):
    n, island = _short_of_power(mwh, hours, sustained, days)
    # Something to size, or the solve has no island rows.
    n.generators.loc["g1", ["p_nom_extendable", "p_nom_max"]] = [True, 10.0]
    island["units"]["g1"]["values"]["unit_mw"] = 10.0
    _, state = n.optimize(
        solver_name="highs", extra_functionality=I.island_extra_functionality(island)
    )
    assert (state == "optimal") is holds, state


@pytest.mark.live_solve
@pytest.mark.parametrize(
    "hours, sustained, row", [(24.0, 24.0, False), (24.0, 23.0, True)]
)
def test_a_ride_through_as_long_as_the_fuel_needs_no_second_row(hours, sustained, row):
    n, island = _short_of_power(9.0, hours, sustained)
    n.generators.loc["g1", ["p_nom_extendable", "p_nom_max"]] = [True, 10.0]
    island["units"]["g1"]["values"]["unit_mw"] = 10.0
    n.optimize(
        solver_name="highs", extra_functionality=I.island_extra_functionality(island)
    )
    assert any("Island-fuel-ride" in c for c in n.model.constraints) is row


@pytest.mark.parametrize(
    "hours, cyclic, want",
    [
        (4.0, True, [6, 12, 18, 12]),
        # Cut off at the end of the period.
        (4.0, False, [6, 12, 18, 10]),
        # Two steps of 2 h and half a step.
        (5.0, True, [10, 17, 19, 14]),
        (5.0, False, [10, 17, 18, 10]),
        # Longer than the 8 h the plan knows: all of them, then on from the start.
        (12.0, False, [30, 36, 42, 36]),
        (13.0, False, [34, 41, 43, 38]),
    ],
)
def test_the_energy_of_an_outage_from_every_step_on(hours, cyclic, want):
    import linopy
    import pandas as pd

    m = linopy.Model()
    d = m.add_variables(coords=[pd.RangeIndex(4, name="snapshot")], name="d")
    out = I._outage_sum(d, hours, 2.0, 4, cyclic)
    mw = {int(v): x for v, x in zip(d.labels.values, (1.0, 2.0, 4.0, 5.0))}
    got = [
        sum(float(c) * mw.get(int(v), 0.0) for c, v in zip(cs, vs) if v >= 0)
        for cs, vs in zip(out.coeffs.values, out.vars.values)
    ]
    assert got == want


@pytest.mark.live_solve
def test_the_check_of_a_plan_counts_the_batteries_too():
    n, island = _short_of_power(2.81)
    island["requirements"]["fuel_pipeline_holds"] = True
    out = _solved(n, island)
    assert out["state"] == S.SURVIVES, out["reason"]
    assert "gensets_short" not in out["fuel"]
    assert "The generators and the batteries together" in I.fuel_notes(out)
    n, island = _short_of_power(2.79)
    assert _solved(n, island)["state"] == S.FAILS


@pytest.mark.live_solve
def test_the_staged_data_centre_is_planned_the_same_with_and_without_the_tick(tmp_path):
    """Its two small batteries carry what the engines lack with one of them out, so no engine is added for them."""
    from project_templates import eh_templates as T
    from services.adequacy.island_config import load_island_config

    T.write_sidecars(tmp_path, "eh_datacenter_staged")
    plans = []
    for holds in (False, True):
        n = T.BUILDERS["eh_datacenter_staged"]()
        island = load_island_config(tmp_path / "island_config.json")
        island["requirements"]["fuel_pipeline_holds"] = holds
        extra = I.island_extra_functionality(island)
        kw = {"solver_name": "highs", "multi_investment_periods": True}
        assert n.optimize(extra_functionality=extra, **kw) == ("ok", "optimal")
        engines = n.generators.p_nom_opt.filter(like="genset_new")
        plans.append([n.objective, *engines, *n.storage_units.p_nom_opt])
    assert plans[0] == pytest.approx(plans[1], rel=1e-6, abs=1e-6)
    assert plans[0][0] == pytest.approx(470_281_867, rel=1e-6)
    assert plans[0][1:4] == pytest.approx([3.333, 0.041, 16.687], abs=1e-2)
