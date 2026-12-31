"""The shared shapes (track Shapes): a read of the project that no engine uses, so no figure can change by it."""

from __future__ import annotations

import json
import pathlib
import re

import pytest
from project_templates import eh_site, eh_templates

from harness.catalogue_tools import shapes as schema
from services.shapes import unit
from services.shapes.source import SAVED, ShapeUnavailable, Source, kinds, open_or_saved
from tests import test_dc_study_chain_read_tools as reads
from tests import test_viewer_role_gate as gate
from tests.test_viewer_role_gate import as_user, baseline, world  # noqa: F401  fixtures

BACKEND = pathlib.Path(__file__).resolve().parents[1]
NETWORKS = {**eh_templates.BUILDERS,
            **{t: (lambda t=t: eh_site.build_eh_site({"site_type": t})) for t in eh_site.SITE_TYPES}}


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
        if re.search(r"services\.shapes|from services import .*\bshapes\b", path.read_text("utf-8")):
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
    seen += [("Link", i) for i, row in n.links.iterrows() if not unit.link_converts(n, row)]
    rows = [(c, i) for c, frame in (("Generator", n.generators), ("StorageUnit", n.storage_units),
                                    ("Store", n.stores), ("Link", n.links)) for i in frame.index]
    assert sorted(seen) == sorted(rows)


def _two_sizes():
    n = eh_templates.BUILDERS["eh_microgrid"]()
    name = n.generators.index[0]
    n.generators.loc[name, "p_nom_mod"] = 5.0
    return n, name


def test_two_places_with_different_sizes_show_both_and_choose_none():
    from types import SimpleNamespace

    n, name = _two_sizes()
    got = next(u for u in _all_units(n, config=SimpleNamespace(firm_power_unit_mw={name: 2.0})) if u["name"] == name)
    assert got["unit_size"]["value"] == "not set" and got["unit_size"]["conflict"]
    assert [p["mw"] for p in got["unit_size"]["places"]] == [2.0, 5.0]


@pytest.mark.parametrize("size", ["many", 10 ** 400, float("nan"), [[1]]])
def test_a_size_that_cannot_be_used_says_so(size):
    from types import SimpleNamespace

    n, name = _two_sizes()
    got = next(u for u in _all_units(n, config=SimpleNamespace(firm_power_unit_mw={name: size})) if u["name"] == name)
    assert got["unit_size"]["value"] == "cannot be read"


def test_hostile_values_still_give_a_small_answer():
    n = eh_templates.BUILDERS["eh_microgrid"]()
    name = n.generators.index[0]
    n.generators.loc[name, "carrier"] = "x\ud800" + "y" * 5000
    n.generators.loc[name, ["p_nom", "marginal_cost", "build_year"]] = [float("inf"), float("nan"), -3]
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
    assert reads._result(world, "get_project_shape", {"shape": "unit"}, user=world["viewer"]) == served.json()
    assert gate._state(world) == before and _files(world["path"]) == files
    assert as_user(world["viewer"]).get(url.replace("/unit", "/nothing")).status_code == 404


def test_someone_who_may_not_open_the_project_gets_nothing(world, as_user):
    member = gate._member(world["session_local"], gate._org_of(world))
    assert as_user(member).get(f"/api/projects/{world['project']}/shapes/unit").status_code == 404


def test_the_saved_project_is_read_when_it_is_not_open_and_damage_is_named(tmp_path):
    n = eh_templates.BUILDERS["eh_microgrid"]()
    n.export_to_netcdf(str(tmp_path / "network.nc"))
    with open_or_saved("no-such-key", tmp_path) as source:          # an old project: the network only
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
    with pytest.raises(ShapeUnavailable) as refused, open_or_saved("no-such-key", tmp_path):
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
