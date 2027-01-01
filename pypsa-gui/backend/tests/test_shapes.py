"""The shared shapes (track Shapes): a read of the project that no engine uses, so no figure can change by it."""

# ruff: noqa: F811  pytest fixtures shadow their imports
from __future__ import annotations

import contextlib
import json
import pathlib
import re
from types import SimpleNamespace

import pytest
from project_templates import eh_site, eh_templates

from harness.catalogue_tools import shapes as schema
from services.shapes import unit
from services.shapes.source import SAVED, ShapeUnavailable, Source, kinds, open_or_saved
from tests import test_dc_study_chain_read_tools as reads
from tests import test_viewer_role_gate as gate
from tests.test_viewer_role_gate import as_user, baseline, world  # noqa: F401  fixtures

BACKEND = pathlib.Path(__file__).resolve().parents[1]
NETWORKS = {
    **eh_templates.BUILDERS,
    **{
        t: (lambda t=t: eh_site.build_eh_site({"site_type": t}))
        for t in eh_site.SITE_TYPES
    },
}


def _source(n, config=None, island=None, problems=None, solved=False):
    return Source(n, config, island, "x", solved, False, problems or {})


def _all_units(n, **kwargs):
    out, offset = [], 0
    while True:
        page = unit.read(_source(n, **kwargs), offset=offset)
        json.dumps(page, allow_nan=False).encode("utf-8")
        out += page["units"]
        offset += len(page["units"])
        if not page["left_out"]:
            return out


def test_only_the_shapes_route_reads_the_shapes():
    users = []
    for path in BACKEND.rglob("*.py"):
        rel = path.relative_to(BACKEND).as_posix()
        if rel.startswith(("tests/", "services/shapes/")):
            continue
        if re.search(
            r"services\.shapes|from services import .*\bshapes\b",
            path.read_text("utf-8"),
        ):
            users.append(rel)
    assert users == ["routers/shapes.py"]


def test_the_shapes_offered_are_the_shapes_there_are():
    assert sorted(schema.SHAPE_ENUM) == sorted(kinds())


@pytest.mark.parametrize("template", sorted(NETWORKS))
def test_every_row_of_a_template_is_a_unit_a_part_of_one_or_a_connection(template):
    n = NETWORKS[template]()
    before = n.copy()
    units = _all_units(n)
    assert n.equals(before)
    assert not [u for u in units if "error" in u]
    seen = [(u["component"], u["name"]) for u in units]
    seen += [("Link", part) for u in units for part in u.get("parts", {}).values()]
    seen += [
        ("Link", i) for i, row in n.links.iterrows() if not unit.link_converts(n, row)
    ]
    rows = [
        (c, i)
        for c, frame in (
            ("Generator", n.generators),
            ("StorageUnit", n.storage_units),
            ("Store", n.stores),
            ("Link", n.links),
        )
        for i in frame.index
    ]
    assert sorted(seen) == sorted(rows)


def _two_sizes():
    n = eh_templates.BUILDERS["eh_microgrid"]()
    name = n.generators.index[0]
    n.generators.loc[name, "p_nom_mod"] = 5.0
    return n, name


def test_two_places_with_different_sizes_show_both_and_choose_none():
    from types import SimpleNamespace

    n, name = _two_sizes()
    got = next(
        u
        for u in _all_units(n, config=SimpleNamespace(firm_power_unit_mw={name: 2.0}))
        if u["name"] == name
    )
    assert got["unit_size"]["value"] == "not set" and got["unit_size"]["conflict"]
    assert [p["mw"] for p in got["unit_size"]["places"]] == [2.0, 5.0]


@pytest.mark.parametrize("size", ["many", 10**400, float("nan"), [[1]]])
def test_a_size_that_cannot_be_used_says_so(size):
    from types import SimpleNamespace

    n, name = _two_sizes()
    got = next(
        u
        for u in _all_units(n, config=SimpleNamespace(firm_power_unit_mw={name: size}))
        if u["name"] == name
    )
    assert got["unit_size"]["value"] == "cannot be read"


def test_hostile_values_still_give_a_small_answer():
    n = eh_templates.BUILDERS["eh_microgrid"]()
    name = n.generators.index[0]
    n.generators.loc[name, "carrier"] = "x\ud800" + "y" * 5000
    n.generators.loc[name, ["p_nom", "marginal_cost", "build_year"]] = [
        float("inf"),
        float("nan"),
        -3,
    ]
    got = next(u for u in _all_units(n) if u["name"] == name)
    assert len(got["kind"]) <= 100 and got["size"][0]["value"] == "cannot be read"
    assert got["years"]["built"]["value"] == "not set"


def test_a_capacity_a_solve_has_not_worked_out_is_not_a_number():
    n = eh_templates.BUILDERS["eh_microgrid"]()
    name = n.generators.index[0]
    n.generators.loc[name, "p_nom_extendable"] = True
    got = next(u for u in _all_units(n) if u["name"] == name)
    assert got["size"][0]["value"] == "not set"


def _files(path):
    return {p.name: p.read_bytes() for p in path.iterdir() if p.is_file()}


def test_a_viewer_reads_and_nothing_is_written(world, as_user):
    before, files = gate._state(world), _files(world["path"])
    url = f"/api/projects/{world['project']}/shapes/unit"
    served = as_user(world["viewer"]).get(url)
    assert served.status_code == 200, served.text
    assert (
        reads._result(
            world, "get_project_shape", {"shape": "unit"}, user=world["viewer"]
        )
        == served.json()
    )
    assert gate._state(world) == before and _files(world["path"]) == files
    assert (
        as_user(world["viewer"]).get(url.replace("/unit", "/nothing")).status_code
        == 404
    )


def test_someone_who_may_not_open_the_project_gets_nothing(world, as_user):
    member = gate._member(world["session_local"], gate._org_of(world))
    assert (
        as_user(member).get(f"/api/projects/{world['project']}/shapes/unit").status_code
        == 404
    )


def test_the_saved_project_is_read_when_it_is_not_open_and_damage_is_named(tmp_path):
    n = eh_templates.BUILDERS["eh_microgrid"]()
    n.export_to_netcdf(str(tmp_path / "network.nc"))
    with open_or_saved(
        "no-such-key", tmp_path
    ) as source:  # an old project: the network only
        assert (source.state, source.problems) == (SAVED, {})
        assert unit.read(source)["total"]
    (tmp_path / "solver_config.json").write_text("[" * 100_000)
    (tmp_path / "island_config.json").write_bytes(b"\xff\xfe")
    files = _files(tmp_path)
    with open_or_saved("no-such-key", tmp_path) as source:
        assert sorted(source.problems) == ["island settings", "solver settings"]
        first = unit.read(source)["units"][0]
        assert first["unit_size"]["value"] == "cannot be read"
    assert _files(tmp_path) == files
    (tmp_path / "network.nc").write_bytes(b"not a network")
    with (
        pytest.raises(ShapeUnavailable) as refused,
        open_or_saved("no-such-key", tmp_path),
    ):
        pass
    assert refused.value.status == 422


def test_a_second_read_of_a_project_being_read_is_refused():
    from routers.shapes import _one_read

    with _one_read("a"), _one_read("b"):
        for key in ("a", "c"):
            with pytest.raises(ShapeUnavailable) as refused, _one_read(key):
                pass
            assert refused.value.status == 409
    with _one_read("a"):
        pass


def _hub(**kwargs):
    import pypsa

    n = pypsa.Network()
    for bus, carrier in (("e", "AC"), ("e2", "AC"), ("h", "H2"), ("b", "battery")):
        n.add("Bus", bus, carrier=carrier, x=1.0, y=2.0)
    n.add("Link", "tie", bus0="e", bus1="e2", p_nom=7.0)
    n.add(
        "Link",
        "electrolyser",
        bus0="e",
        bus1="h",
        p_nom=10.0,
        carrier="electrolysis",
        capital_cost=3.0,
        overnight_cost=4.0,
        build_year=2025,
        lifetime=20,
    )
    n.add(
        "Generator",
        "gas",
        bus="e",
        p_nom=50.0,
        p_nom_extendable=True,
        carrier="OCGT",
        marginal_cost=9.0,
    )
    n.add("StorageUnit", "psh", bus="e", p_nom=4.0, carrier="PHS")
    return n


def _by_name(n, **kwargs):
    return {u["name"]: u for u in _all_units(n, **kwargs)}


def test_a_link_between_two_kinds_of_energy_is_a_unit_and_between_one_is_not():
    got = _by_name(_hub())
    assert "electrolyser" in got and "tie" not in got
    el = got["electrolyser"]
    assert (el["buses"], el["energy"], el["kind"]) == (
        ["e", "h"],
        ["AC", "H2"],
        "electrolysis",
    )
    assert el["size"] == [
        {"year": "all", "unit": "MW", "value": 10.0, "how": "as stored in the network"}
    ]
    assert el["place"] == {"bus": "e", "coordinates": [1.0, 2.0]}


def test_costs_years_and_their_sources():
    from types import SimpleNamespace

    got = _by_name(_hub(), config=SimpleNamespace(finance={"currency_year": 2024}))[
        "electrolyser"
    ]
    assert (
        got["years"]["built"]["value"] == 2025
        and got["years"]["lifetime"]["value"] == 20
    )
    assert got["cost"]["capital_cost"] == {
        "value": 3.0,
        "source": {"kind": "imported", "text": "capital_cost in the network"},
        "money": {"year": "not recorded"},
    }
    assert (
        got["cost"]["overnight_cost"]["value"] == 4.0
        and got["cost"]["purchase_year"]["value"] == 2025
    )
    assert got["cost"]["marginal_cost"]["value"] == "0 or not set"
    assert got["cost"]["case_money_year"]["value"] == 2024
    for bad in (True, "2024", 10**30, None):
        other = _by_name(
            _hub(), config=SimpleNamespace(finance={"currency_year": bad})
        )["gas"]
        assert other["cost"]["case_money_year"]["value"] == "not set"
    lost = _by_name(_hub(), problems={"solver settings": True})["gas"]
    assert lost["cost"]["case_money_year"]["value"] == "cannot be read"
    assert lost["cost"]["marginal_cost"]["value"] == 9.0


def test_a_solved_capacity_is_the_one_the_solve_chose_even_when_it_is_nothing():
    n = _hub()
    for chosen in (33.0, 0.0):
        n.generators.loc["gas", "p_nom_opt"] = chosen
        got = next(u for u in _all_units(n, solved=True) if u["name"] == "gas")
        assert got["size"][0] == {
            "year": "all",
            "unit": "MW",
            "value": chosen,
            "how": "calculated",
        }
    stale = unit.read(Source(n, None, None, "x", True, True, {}), only="gas")["units"][
        0
    ]
    assert stale["size"][0]["how"] == "calculated; the solve is out of date"


def test_each_year_says_whether_the_row_is_in_service_and_how_large_it_is():
    n = _hub()
    n.set_investment_periods([2025, 2030, 2050])
    n.meta = {"vintage_results": {"Generator": {"gas": {"per_period": {}}}}}
    got = _by_name(n)["electrolyser"]
    assert got["years"]["in_service"] == [2025, 2030]
    assert [(s["year"], s["value"]) for s in got["size"]] == [
        (2025, 10.0),
        (2030, 10.0),
        (2050, 0.0),
    ]


def test_a_failure_rate_is_the_one_a_study_uses_with_its_source():
    n = _hub()
    n.generators.loc["gas", ["outage_rate_value", "mttr_hours"]] = [0.05, 12.0]
    got = _by_name(n)
    assert got["gas"]["failures"] == {
        "rate": 0.05,
        "basis": "FOR",
        "hours_to_repair": 12.0,
        "assumed": False,
        "source": {"kind": "user", "text": "asset"},
    }
    assert got["psh"]["failures"] == "not set" or got["psh"]["failures"]["assumed"]


def test_one_row_by_name_and_a_page_from_an_offset():
    n = _hub()
    for i in range(60):
        n.add("Generator", f"g{i}", bus="e", p_nom=1.0)
    first, rest = unit.read(_source(n)), unit.read(_source(n), offset=50)
    assert (len(first["units"]), first["left_out"], first["total"]) == (50, 13, 63)
    assert (len(rest["units"]), rest["left_out"], rest["offset"]) == (13, 0, 50)
    assert [u["name"] for u in unit.read(_source(n), only="psh")["units"]] == ["psh"]


def _split(**kwargs):
    from services.solver.split_storage import add_split_storage

    n = _hub()
    add_split_storage(
        n, "bat", "e", "energy_bess", p_nom=8.0, hours=(2.0, 4.0), **kwargs
    )
    return n


def test_a_split_storage_shows_the_power_and_cost_of_its_two_links():
    n = _split(power_capital_cost=6.0, efficiency_discharge=0.9)
    got = _by_name(n)["bat"]
    assert set(got["parts"]) == {"charger", "discharger"}
    discharger = n.links.loc[got["parts"]["discharger"]]
    assert (
        got["power"]["charger"][0]["value"]
        == n.links.at[got["parts"]["charger"], "p_nom"]
    )
    assert got["power"]["discharger"][0]["value"] == pytest.approx(
        discharger["p_nom"] * 0.9
    )
    assert (
        set(got["parts_cost"])
        == set(got["power_unit_size"])
        == {"charger", "discharger"}
    )
    assert got["parts_cost"]["charger"]["capital_cost"]["value"] == 6.0


def test_a_store_built_in_steps_has_its_size_per_year():
    n = _hub()
    n.set_investment_periods([2030, 2040])
    n.add("Bus", "s", carrier="battery")
    n.add(
        "Store",
        "tank",
        bus="s",
        e_nom=0.0,
        e_nom_extendable=True,
        build_year=2030,
        lifetime=40,
    )
    n.stores.loc["tank", "e_nom_opt"] = 30.0
    n.meta["vintage_results"] = {
        "Store": {
            "tank": {
                "initial_capacity": 0.0,
                "periods": [
                    {"build_year": 2030, "p_nom_opt": 10.0},
                    {"build_year": 2040, "p_nom_opt": 20.0},
                ],
            }
        }
    }
    got = next(u for u in _all_units(n, solved=True) if u["name"] == "tank")
    assert [s["value"] for s in got["size"]] == [10.0, 30.0]


def test_an_entered_unit_size_counts_and_an_assumed_one_does_not_make_a_conflict():
    from types import SimpleNamespace

    n = _hub()
    island = {
        "units": {
            "psh": {},
            "electrolyser": {"unit_mw": {"value": 2.0, "source": "assumed"}},
        }
    }
    config = SimpleNamespace(firm_power_unit_mw={"electrolyser": 5.0})
    got = _by_name(n, config=config, island=island)["electrolyser"]["unit_size"]
    assert (got["value"], got["assumed"], got.get("conflict")) == (5.0, False, None)
    assert [p["assumed"] for p in got["places"]] == [False, True]


def test_no_unit_size_says_a_study_counts_one_unit():
    got = _by_name(_hub())["psh"]["unit_size"]
    assert (got["value"], got["assumed"]) == ("not set", True) and "one unit" in got[
        "why"
    ]


def test_a_failure_rate_a_study_refuses_says_so():
    n = _hub()
    n.generators["outage_rate_value"] = 1.5
    n.generators["outage_rate_basis"] = "FOR"
    n.generators["mttr_hours"] = 6.0
    got = _by_name(n)["gas"]["failures"]
    assert got["rate"] == 1.5 and "refuses" in got["cannot_be_used"]


def test_a_value_edit_that_kept_the_results_makes_them_out_of_date(tmp_path):
    from services.dispatch_status import EDIT_KEPT_KEY
    from services.shapes.source import _is_out_of_date

    n = _hub()
    assert _is_out_of_date(n, "fresh", None) is False
    n.meta[EDIT_KEPT_KEY] = True
    assert _is_out_of_date(n, "fresh", None) is True


def test_a_name_loses_its_control_characters_and_line_breaks():
    from services.shapes.common import name

    assert name("steam\x00\x1b[31m\nnow") == "steam[31m now"
    assert len(name("y" * 500)) == 100


@pytest.mark.parametrize("template", sorted(NETWORKS))
def test_every_recorded_cost_shows_its_record(template):
    from services.asset_schema import provenance
    from services.results.case_money import _stamp_money

    n = NETWORKS[template]()
    for u in _all_units(n):
        record = provenance.get(n, u["component"], u["name"])
        cost = u["cost"]
        shown = {
            f: cost[f]
            for f in ("overnight_cost", "capital_cost", "fom_cost")
            if f in cost
        }
        for part, fields in cost.get("priced_in_parts", {}).items():
            prefix = f"inv_{part}"
            shown.update({f"{prefix}_{f}": entry for f, entry in fields.items()})
        for column, entry in shown.items():
            if column not in record or not isinstance(entry["value"], float):
                continue
            assert entry["source"]["kind"] != "imported", (u["name"], column)
            if entry["source"]["kind"] != "calculated":
                assert entry["source"]["text"] == record[column]["source"]
            if "money" in entry and column != "fom_cost":
                assert entry["money"]["year"] == (
                    _stamp_money(record[column]).year or "not recorded"
                )


def test_a_battery_priced_in_parts_shows_them_its_upkeep_and_its_energy():
    n = NETWORKS["eh_microgrid"]()
    got = _by_name(n)["bess_new"]
    cost = got["cost"]
    assert cost["priced_in_parts"]["power"]["overnight"]["value"] == 213927.9
    assert cost["priced_in_parts"]["energy"]["overnight"]["money"]["year"] == 2025
    assert (
        cost["capital_cost"]["source"]["kind"] == "calculated"
        and cost["fom_cost"]["value"] > 0
    )
    assert cost["overnight_cost"]["value"] == "priced in parts"
    n.storage_units.loc["bess_new", "p_nom_extendable"] = False
    n.storage_units.loc["bess_new", "p_nom"] = 3.0
    assert _by_name(n)["bess_new"]["size"][0]["energy_mwh"] == 12.0


def test_an_hourly_price_is_said_with_its_mean_and_ends():
    n = _hub()
    n.set_snapshots([0, 1])
    n.generators_t.marginal_cost = n.generators_t.marginal_cost.reindex(
        n.snapshots
    ).assign(gas=[10.0, 30.0])
    got = _by_name(n)["gas"]["cost"]["marginal_cost"]
    assert (got["value"], got["mean"], got["lowest"], got["highest"]) == (
        "changes by the hour",
        20.0,
        10.0,
        30.0,
    )


def _retired_first_step():
    n = _hub()
    n.set_investment_periods([2030, 2040, 2050])
    n.add(
        "Generator",
        "steps",
        bus="e",
        p_nom_extendable=True,
        build_year=2030,
        lifetime=15,
    )
    n.generators.loc["steps", "p_nom_opt"] = 60.0
    n.meta["vintage_results"] = {
        "Generator": {
            "steps": {
                "initial_capacity": 0.0,
                "periods": [
                    {"build_year": 2030, "p_nom_opt": 10.0},
                    {"build_year": 2040, "p_nom_opt": 20.0},
                    {"build_year": 2050, "p_nom_opt": 30.0},
                ],
            }
        }
    }
    return n


def test_later_building_steps_count_after_the_first_has_retired():
    from services.adequacy.activity import ActivityContext

    n = _retired_first_step()
    got = next(u for u in _all_units(n, solved=True) if u["name"] == "steps")
    assert [s["value"] for s in got["size"]] == [10.0, 30.0, 50.0]
    assert got["years"]["in_service"] == [2030, 2040, 2050]
    blocks = tuple((p, 0, 0) for p in (2030, 2040, 2050))
    engines = ActivityContext(n, "generators", blocks, cls="Generator")
    assert engines.capacity_by_period("steps", n.generators.loc["steps"]) == [
        10.0,
        30.0,
        50.0,
    ]


def test_hours_that_cannot_be_read_are_not_zero_energy():
    n = _hub()
    n.storage_units.loc["psh", "max_hours"] = float("nan")
    got = _by_name(n)["psh"]["size"][0]
    assert got["energy_mwh"] == "cannot be read" and got["value"] != "cannot be read"


def test_outages_already_in_the_availability_series_are_said():
    n = _hub()
    n.generators.loc["gas", "outage_rate_value"] = 0.05
    n.generators.loc["gas", "p_max_pu"] = 0.9
    n.generators["p_max_pu_includes_outages"] = n.generators.index == "gas"
    got = _by_name(n)["gas"]["failures"]
    assert got["rate"] == 0.0 and "already holds the outages" in got["why"]


def test_an_assumed_rate_shows_both_ends():
    n = _hub()
    n.generators["outage_range"] = ""
    n.generators.loc["gas", "outage_range"] = "own"
    from services.adequacy.assumed_ranges import BAD_COLS, GOOD_COLS

    for column, value in zip((*GOOD_COLS, *BAD_COLS), (2.0, 10.0, 4.0, 20.0)):
        n.generators.loc["gas", column] = value
    got = _by_name(n)["gas"]["failures"]
    assert got["source"]["kind"] == "assumed"
    good, bad = got["ends"]["good"], got["ends"]["bad"]
    assert (good["hours_to_repair"], bad["hours_to_repair"]) == (10.0, 20.0)
    assert 0 < good["rate"] < bad["rate"]


@pytest.mark.parametrize("template", sorted(NETWORKS))
def test_every_size_is_the_engines(template):
    from services.adequacy.activity import ActivityContext

    n = NETWORKS[template]()
    periods = (
        [int(p) for p in n.investment_periods] if len(n.investment_periods) else ["ALL"]
    )
    blocks = tuple((p, 0, 0) for p in periods)
    for u in _all_units(n, solved=True):
        if "parts" in u:
            continue
        frame = n.components[u["component"]].list_name
        ctx = ActivityContext(n, frame, blocks, cls=u["component"])
        engines = ctx.capacity_by_period(u["name"], getattr(n, frame).loc[u["name"]])
        shown = [s["value"] for s in u["size"]]
        assert len(shown) == len(engines), u["name"]
        assert all(a == b for a, b in zip(shown, engines) if isinstance(a, float)), u[
            "name"
        ]


def test_energy_too_large_to_hold_cannot_be_read():
    n = _hub()
    n.storage_units.loc["psh", ["p_nom", "max_hours"]] = [1e308, 10.0]
    got = _by_name(n)["psh"]["size"][0]
    assert got["energy_mwh"] == "cannot be read"


def test_a_link_with_many_ports_lists_the_first():
    n = _hub()
    n.add("Link", "many", bus0="e", bus1="h")
    for i in range(2, 60):
        n.links[f"bus{i}"] = ""
        n.links.loc["many", f"bus{i}"] = "e"
    got = _by_name(n)["many"]
    assert (len(got["buses"]), len(got["energy"]), got["buses_left_out"]) == (
        50,
        50,
        10,
    )


def test_a_value_typed_over_a_source_is_not_quoted_as_it():
    from services.shapes.unit import _origin

    typed = _origin({"status": "customised", "source": "dea#x"}, "capital_cost")
    assert typed == {"kind": "typed by the user", "text": "before: dea#x"}
    applied = {"status": "customised", "source": "dea#x", "approved_at": "2026"}
    assert _origin(applied, "c")["kind"] == "applied reference, approved"
    assert _origin({**applied, "status": "measured"}, "c")["kind"] == "measured"


def _fork(client, world, name="Fork"):
    r = client.post(f"/api/projects/{world['project']}/scenarios", json={"name": name})
    assert r.status_code < 300, r.text
    with world["session_local"]() as db:
        from db.models import Project

        return str(db.query(Project).filter(Project.name == name).one().id)


def _branch_of(client, project, **params):
    r = client.get(f"/api/projects/{project}/shapes/branch", params=params)
    assert r.status_code == 200, r.text
    json.dumps(r.json(), allow_nan=False)
    return r.json()


def _saved_network(world, project):
    from db.models import Project
    from services import project_registry

    with world["session_local"]() as db:
        import uuid

        return project_registry.project_dir(db.get(Project, uuid.UUID(project)))


def test_a_branch_lists_only_what_differs_and_says_what_it_cannot_tell(world, client):
    import pypsa

    assert _branch_of(client, world["project"])["compared"] is False
    fork = _fork(client, world)
    same = _branch_of(client, fork)
    assert (same["compared"], same["total"], same["settings_that_differ"]) == (
        True,
        0,
        [],
    )
    assert same["files_that_differ"] == [] == same["network_wide"]
    path = _saved_network(world, fork) / "network.nc"
    n = pypsa.Network(str(path))
    bus = n.buses.index[0]
    n.add("Generator", "only_here", bus=bus, p_nom=3.0)
    was = float(n.buses.at[bus, "v_nom"])
    n.buses.loc[bus, "v_nom"] = 111.0
    n.export_to_netcdf(str(path))
    got = _branch_of(client, fork)
    rows = {(r["component"], r["name"]): r for r in got["rows"]}
    assert rows[("generators", "only_here")]["change"] == "only in this branch"
    assert rows[("buses", bus)]["differs"] == [
        {"attribute": "v_nom", "branch": 111.0, "parent": was}
    ]
    assert got["total"] == 2
    assert got["conflicts"].startswith("cannot tell")
    assert _branch_of(client, fork, row="only_here")["total"] == 1


def test_a_parent_the_caller_may_not_open_is_like_no_parent(world, client, as_user):
    from db.models import Project

    fork = _fork(client, world)
    member = gate._member(world["session_local"], gate._org_of(world))
    with world["session_local"]() as db:
        import uuid

        row = db.get(Project, uuid.UUID(fork))
        row.created_by = member
        db.commit()
    got = _branch_of(as_user(member), fork)
    assert got["compared"] is False and "parent" not in got
    assert got["reason"] == _branch_of(client, world["project"])["reason"]


def test_a_series_a_setting_and_a_file_that_differ_are_named(tmp_path):
    from services.shapes import branch

    parent, child = tmp_path / "parent", tmp_path / "child"
    parent.mkdir(), child.mkdir()
    n = eh_templates.BUILDERS["eh_microgrid"]()
    theirs = branch.table(_source(n), parent)
    load = n.loads.index[0]
    n.loads_t.p_set[load] = [float(i) for i in range(len(n.snapshots))]
    (child / "island_config.json").write_text("{}")
    config = SimpleNamespace(discount_rate=0.123)
    got = branch.compare(branch.table(_source(n, config=config), child), theirs)
    assert got["rows"] == [
        {
            "component": "loads",
            "name": load,
            "change": "changed",
            "differs": [{"attribute": "p_set (series)", "series": "differs"}],
            "differs_left_out": 0,
        }
    ]
    assert got["settings_that_differ"] == ["discount_rate"]
    assert got["files_that_differ"] == ["the settings for running without the grid"]
    unread = branch.table(_source(n, problems={"solver settings": True}), child)
    assert "solver settings" in branch.compare(unread, theirs)["not_compared"]


@pytest.mark.parametrize("template", sorted(NETWORKS))
def test_a_save_or_a_solve_alone_is_no_difference(template, tmp_path):
    import pypsa

    import queue
    import threading

    from services import solver_service
    from services.shapes import branch
    from services.solver_service import SolverConfig

    n = NETWORKS[template]()
    n.set_snapshots(n.snapshots[:24])  # a solve of whole years takes too long here
    open_one = branch.table(_source(n), tmp_path)

    def against(other):
        got = branch.compare(open_one, branch.table(_source(other), tmp_path))
        return got["rows"], got["network_wide"], got["settings_that_differ"]

    n.export_to_netcdf(str(tmp_path / "network.nc"))
    assert against(pypsa.Network(str(tmp_path / "network.nc"))) == ([], [], [])
    # The app's own solve, which also writes its records on the network.
    solved = pypsa.Network(str(tmp_path / "network.nc"))
    solver_service.run_simulation(
        SolverConfig(),
        solved,
        threading.Lock(),
        threading.Event(),
        queue.SimpleQueue(),
    )
    assert against(solved) == ([], [], [])
    got = branch.compare(branch.table(_source(solved), tmp_path), open_one)
    assert (got["total"], got["not_compared"]) == (0, [])


def test_the_networks_records_are_compared_or_named(tmp_path):
    from services.shapes import branch

    n = eh_templates.BUILDERS["eh_microgrid"]()
    before = branch.table(_source(n), tmp_path)
    g = n.generators.index[0]
    n.meta.setdefault("asset_params", {}).setdefault("Generator", {}).setdefault(g, {})[
        "overnight_cost"
    ] = {"value": 2.0, "source": "quote"}
    n.meta["energization"] = {"Generator": {g: 2030}}
    n.meta["vintage_bounds"] = {"Generator": {g: {"2030": {"p_nom_max": 1.0}}}}
    n.meta["zzz"] = 1
    got = branch.compare(branch.table(_source(n), tmp_path), before)
    assert [d["attribute"] for d in got["rows"][0]["differs"]] == [
        "overnight_cost (record)"
    ]
    assert got["network_wide"] == [
        "the network's record: energization",
        "the network's record: vintage_bounds",
    ]
    assert got["not_compared"] == ["the network's record: zzz"]


def test_blanks_a_default_series_and_a_typed_line_are_no_difference(tmp_path):
    import pypsa

    from services.shapes import branch

    n = eh_templates.BUILDERS["eh_microgrid"]()
    # The template names an outage range for some rows; without the column, a blank one is what is added here.
    n.generators.drop(
        columns=["outage_range", "p_max_pu_includes_outages"],
        errors="ignore",
        inplace=True,
    )
    before = branch.table(_source(n), tmp_path)
    n.generators["outage_range"] = ""
    n.generators["p_max_pu_includes_outages"] = 0.0
    g = n.generators.index[0]
    n.generators_t.marginal_cost[g] = float(n.generators.at[g, "marginal_cost"])
    b = n.buses.index[0]
    n.add("Bus", "zz")
    n.add("Load", "zz", bus=b)
    n.add("Link", "zz", bus0=b, bus1="zz")
    n.export_to_netcdf(str(tmp_path / "added.nc"))
    saved = branch.table(_source(pypsa.Network(str(tmp_path / "added.nc"))), tmp_path)
    added = branch.compare(saved, before)
    assert [r["change"] for r in added["rows"]] == ["only in this branch"] * 3
    for component, row in (("Link", "zz"), ("Load", "zz"), ("Bus", "zz")):
        n.remove(component, row)
    assert branch.compare(before, branch.table(_source(n), tmp_path))["total"] == 0
    # A series that moves a fixed value of its own is a difference, even at the default.
    n.generators.loc[g, "p_max_pu"] = 0.5
    halved = branch.table(_source(n), tmp_path)
    n.generators_t.p_max_pu[g] = 1.0
    got = branch.compare(branch.table(_source(n), tmp_path), halved)
    assert got["total"] == 1
    del n.generators_t.p_max_pu[g]
    n.generators.loc[g, "p_max_pu"] = 1.0
    n.generators.loc[g, "p_max_pu_includes_outages"] = 0.0
    n.generators["note"] = "x" * 200
    long = branch.table(_source(n), tmp_path)
    n.generators["note"] = "x" * 199 + "y"
    got = branch.compare(branch.table(_source(n), tmp_path), long)["rows"]
    assert got[0]["differs"][0]["note"] == "differs further on"
    del n.generators["note"]
    n.generators.loc[g, "active"] = False
    got = branch.compare(branch.table(_source(n), tmp_path), before)["rows"]
    assert got[0]["differs"] == [
        {"attribute": "active", "branch": False, "parent": True}
    ]


def test_unreadable_settings_list_no_setting_as_different(tmp_path):
    from services.shapes import branch

    n = eh_templates.BUILDERS["eh_microgrid"]()
    theirs = branch.table(
        _source(n, config=SimpleNamespace(discount_rate=0.3)), tmp_path
    )
    mine = branch.table(_source(n, problems={"solver settings": True}), tmp_path)
    got = branch.compare(mine, theirs)
    assert got["settings_that_differ"] == []
    assert "solver settings" in got["not_compared"]


def test_a_page_of_long_differences_stays_under_a_megabyte(tmp_path):
    import json

    import pypsa

    from services.shapes import branch

    def table(letter):
        n = pypsa.Network()
        buses = [f"{i:03d}" + "é" * 200 for i in range(60)]
        n.add("Bus", buses)
        for i in range(25):
            n.buses[f"{i:02d}" + "é" * 200] = letter * 200
        return branch.table(_source(n), tmp_path)

    mine, theirs = table("é"), table("ü")
    got = branch.compare(mine, theirs)
    assert len(json.dumps(got, ensure_ascii=False).encode()) < 1_000_000
    assert 0 < len(got["rows"]) < 50
    assert got["left_out"] == got["total"] - len(got["rows"])
    following = branch.compare(mine, theirs, offset=len(got["rows"]))
    assert following["rows"][0]["name"] != got["rows"][-1]["name"]


def test_the_branch_network_is_gone_before_the_parent_is_loaded(
    world, client, monkeypatch
):
    import weakref

    from routers import shapes as route

    fork = _fork(client, world)
    real, held, alive = route.open_or_saved, [], []

    @contextlib.contextmanager
    def watched(key, directory):
        alive.extend(ref() is not None for ref in held)
        with real(key, directory) as source:
            if not source.state.startswith("open"):
                held.append(weakref.ref(source.network))
            yield source

    monkeypatch.setattr(route, "open_or_saved", watched)
    assert _branch_of(client, fork)["compared"] is True
    assert held and alive == [False]
