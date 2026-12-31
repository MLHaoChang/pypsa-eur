# ruff: noqa: F811  pytest fixtures shadow their imports
"""Shape "need": the needs, products and goal of a project, over every template."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from services.solver_service import SolverConfig
from services import site_facts, template_marker
from services.adequacy import critical_load, demand
from services.integrated_design import goal as G
from services.shapes import need
from services.shapes.source import Source, open_or_saved
from tests.test_shapes import NETWORKS


def _source(n, config=None, marker=None, island=None, problems=None):
    return Source(n, config, island, "x", False, False, problems or {}, marker)


def _rows(out):
    return {r["energy"]: r for r in out["needs"]}


def _listed_targets(out):
    lists = [r["targets"] for r in out["needs"]]
    lists += [p["targets"] for p in out["products"]]
    lists += [out["site_targets"], out["targets_without_a_load"]]
    return [
        (t["index"], t["subject"], t.get("product"))
        for x in lists
        if isinstance(x, list)
        for t in x
    ]


@pytest.mark.parametrize("template", sorted(NETWORKS))
def test_needs_products_and_targets_are_those_of_the_engines(template):
    n, marker = NETWORKS[template](), template_marker.shipped_marker(template)
    config = SolverConfig()
    out = need.read(_source(n, config, marker))
    assert out["cannot_be_read_parts"] == []
    named = [row["name"] for r in out["needs"] for row in r["load_rows"]]
    assert sorted(named) == sorted(map(str, demand.loads_in_service(n)))
    products = site_facts.products(marker, n, config)
    assert [p["id"] for p in out["products"]] == [p.id for p in products]
    assert [p["contract"] for p in out["products"]] == [p.contract for p in products]
    mapping = vars(config)
    read = G.read(mapping, marker, G.offer_of(marker, n, mapping))
    assert sorted(_listed_targets(out), key=str) == sorted(((t.index, t.subject, t.product) for t in read.goal.targets), key=str)  # fmt: skip
    json.dumps(out, allow_nan=False)


def _microgrid():
    return NETWORKS["eh_microgrid"]()


def test_the_highest_load_is_the_highest_sum_at_one_time():
    n = _microgrid()
    row = _rows(need.read(_source(n)))["electrical"]
    series = n.loads_t.p_set
    fixed = n.loads.p_set[~n.loads.index.isin(series.columns)].sum()
    assert row["highest_mw_before_growth"] == pytest.approx(
        (series.sum(axis=1) + fixed).max()
    )


def test_a_need_without_a_target_is_not_set():
    n = _microgrid()
    out = need.read(
        _source(n, SimpleNamespace(design_goal={"minimise": "capex", "targets": []}))
    )
    assert _rows(out)["electrical"]["targets"] == "not set"
    assert out["site_targets"] == "not set"


def test_a_goal_on_something_the_site_no_longer_has_is_shown_and_not_dropped():
    n = _microgrid()
    stored = {"minimise": "capex", "targets": [{"index": "share_delivered", "subject": "product", "product": "gone", "share_of": "contract", "limit": 0.9}]}  # fmt: skip
    out = need.read(_source(n, SimpleNamespace(design_goal=stored)))
    assert "cannot be read" in out["goal"]["error"]
    assert [t["product"] for t in out["goal"]["stored_targets"]] == ["gone"]


def test_what_happens_when_supply_is_short_and_what_may_be_reduced_for_money():
    n = _microgrid()
    must = _rows(need.read(_source(n, SimpleNamespace(voll=0.0))))["electrical"]
    assert must["if_missed"].startswith("must be supplied")
    bus = str(n.loads.bus.iloc[0])
    config = SimpleNamespace(
        voll=3000.0, dsr_price_eur_per_mwh=50.0, dsr_share_of_load=0.1, dsr_buses=[bus]
    )
    row = _rows(need.read(_source(n, config)))["electrical"]
    assert row["if_missed"] == {"may_go_without_supply_at_eur_per_mwh": 3000.0}
    assert row["load_rows"][0]["may_be_reduced_for_money"] == {
        "share_of_load": 0.1,
        "eur_per_mwh": 50.0,
    }
    unread = need.read(_source(n, None, problems={"solver settings": True}))
    assert _rows(unread)["electrical"]["if_missed"] == "cannot be read"
    assert "solver settings" in unread["goal"]["error"]


def test_marks_that_differ_between_the_bus_and_the_island_file_are_shown():
    n = _microgrid()
    load = str(n.loads.index[0])
    n.buses[critical_load.COLUMN] = False
    n.loads[critical_load.COLUMN] = False
    n.loads.loc[load, critical_load.COLUMN] = True
    island = {
        "units": {
            "not-there": {"kind": "load", "critical": True},
            load: {"kind": "load", "critical": True},
        }
    }
    row = _rows(need.read(_source(n, island=island)))["electrical"]
    assert [r for r in row["load_rows"] if r["name"] == load][0]["marked_by"] == [
        "load mark",
        "island file",
    ]
    assert row["critical_marks_differ"] is False


def test_only_and_offset_choose_the_energy_types():
    n = _microgrid()
    assert [r["energy"] for r in need.read(_source(n), only="electrical")["needs"]] == [
        "electrical"
    ]
    out = need.read(_source(n), offset=99)
    assert out["needs"] == [] and out["left_out"] == 0


def test_the_data_centres_share_is_of_the_whole_facility():
    out = need.read(
        _source(_microgrid(), marker={"dc_load": {"spec": {"critical_share": 0.4}}})
    )
    assert (
        out["critical_load_share_of_data_centre"]["share_of_the_whole_facility_load"]
        == 0.4
    )


def test_a_saved_project_is_read_with_its_metadata(tmp_path):
    _microgrid().export_to_netcdf(tmp_path / "network.nc")
    (tmp_path / "eh_template.json").write_text(
        json.dumps(template_marker.shipped_marker("eh_microgrid"))
    )
    with open_or_saved("shape-need-not-open", tmp_path) as source:
        assert source.marker is not None
        assert need.read(source)["needs"]
