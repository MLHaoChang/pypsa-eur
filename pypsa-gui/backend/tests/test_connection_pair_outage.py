# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""OUTAGE-DATA-4: a grid connection metered by two Links fails as one.

An import Link and a Link with its buses reversed, both one-way and alone
between their buses, are one connection. The class-B ranking takes both out in
one contingency; every other layout keeps one contingency per Link.
"""

from __future__ import annotations

import math
import queue

import pandas as pd
import pypsa
import pytest

from services.adequacy import sweep as S
from services.pypsa_service import PyPSAService
from services.solver_service import SolverConfig

NAN = float("nan")


def _site(imp=(0.002, 12.0), exp=None, import_basis="FOR"):
    """A grid, a site with a load, and the connection's two meters."""
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=2, freq="h"))
    n.add("Carrier", "AC")
    n.add("Bus", "grid", carrier="AC")
    n.add("Bus", "site", carrier="AC")
    n.add("Generator", "supply", bus="grid", p_nom=500.0, marginal_cost=50.0)
    n.add("Generator", "wind", bus="site", p_nom=30.0, marginal_cost=0.0)
    n.add("Load", "works", bus="site", p_set=40.0)
    n.add("Load", "town", bus="grid", p_set=5.0)
    n.add("Link", "imp", bus0="grid", bus1="site", carrier="AC", p_nom=100.0)
    n.add("Link", "exp", bus0="site", bus1="grid", carrier="AC", p_nom=80.0)
    n.links["eh_role"] = ["grid_import", ""]
    n.links["outage_rate_basis"] = [import_basis, "FOR"]
    for col, i in (("outage_rate_value", 0), ("mttr_hours", 1)):
        n.links[col] = [x[i] if x else NAN for x in (imp, exp)]
    return n


def _rows(n):
    cons, refused = S.class_b_scan(n)
    return [(c["meta"]["name"], c["meta"].get("also_out")) for c in cons], refused


def _closed(n, contingency):
    """The Links with no capacity either way while the contingency holds."""
    undo = contingency["mutate"](n)
    shut = [
        x
        for x in n.links.index
        if n.links.at[x, "p_max_pu"] == 0
        and n.links.at[x, "p_min_pu"] == 0
        and not any(
            x in t.columns and t[x].abs().max() > 0
            for t in (n.links_t.p_max_pu, n.links_t.p_min_pu)
        )
    ]
    undo()
    return shut


def test_a_pair_is_one_failure_under_the_import_link_and_closes_both():
    n = _site()
    cons, refused = S.class_b_scan(n)
    assert _rows(n) == ([("imp", ["exp"])], [])
    assert cons[0]["id"] == "link:imp:forced_outage"
    assert "connection_note" not in cons[0]["meta"]
    assert _closed(n, cons[0]) == ["imp", "exp"]


def test_the_same_data_on_both_links_is_still_one_failure():
    assert _rows(_site(exp=(0.002, 12.0)))[0] == [("imp", ["exp"])]


def test_data_on_the_export_link_alone_closes_the_import_too():
    n = _site(imp=None, exp=(0.01, 20.0))
    cons, _ = S.class_b_scan(n)
    assert _rows(n)[0] == [("exp", ["imp"])]
    assert cons[0]["meta"]["q"] == 0.01
    assert _closed(n, cons[0]) == ["imp", "exp"]


def test_a_refused_import_basis_is_named_and_the_export_data_serve_the_pair():
    rows, refused = _rows(_site(exp=(0.002, 12.0), import_basis="EAF"))
    assert rows == [("exp", ["imp"])]
    assert [r["name"] for r in refused] == ["imp"]


def test_different_data_keep_two_rows_that_say_they_are_one_connection():
    n = _site(exp=(0.01, 20.0))
    cons, _ = S.class_b_scan(n)
    assert _rows(n)[0] == [("imp", ["exp"]), ("exp", ["imp"])]
    for c in cons:
        assert _closed(n, c) == ["imp", "exp"]
        assert "are the same connection" in c["meta"]["connection_note"]
        assert "do not add the two rows up" in c["meta"]["connection_note"]


def _parallel_import(n):
    n.add("Link", "imp2", bus0="grid", bus1="site", p_nom=100.0, eh_role="grid_import")


def _parallel_export(n):
    n.add("Link", "exp2", bus0="site", bus1="grid", p_nom=100.0, eh_role="")


def _untagged_second_circuit(n):
    n.add("Link", "circuit2", bus0="grid", bus1="site", p_nom=100.0, eh_role="")


def _export_runs_both_ways(n):
    n.links.at["exp", "p_min_pu"] = -1.0


def _import_runs_both_ways_in_its_series(n):
    n.links_t.p_min_pu = pd.DataFrame({"imp": [0.0, -0.5]}, index=n.snapshots)


def _export_runs_both_ways_in_its_series(n):
    n.links_t.p_min_pu = pd.DataFrame({"exp": [0.0, -0.5]}, index=n.snapshots)


@pytest.mark.parametrize(
    "change",
    [
        _parallel_import,
        _parallel_export,
        _untagged_second_circuit,
        _export_runs_both_ways,
        _import_runs_both_ways_in_its_series,
        _export_runs_both_ways_in_its_series,
    ],
)
def test_any_other_layout_is_not_paired_and_the_row_says_so(change):
    n = _site()
    change(n)
    cons, _ = S.class_b_scan(n)
    row = next(c for c in cons if c["meta"]["name"] == "imp")
    assert "also_out" not in row["meta"]
    assert row["meta"]["connection_note"].startswith("Not failed together with exp")
    assert _closed(n, row) == ["imp"]


def test_a_link_to_another_bus_or_without_the_tag_makes_no_pair():
    n = _site()
    n.add("Bus", "town_bus", carrier="AC")
    n.links.at["exp", "bus1"] = "town_bus"
    assert S.connection_pairs(n) == ({}, {})
    n = _site(exp=(0.002, 12.0))
    n.links["eh_role"] = ""
    assert _rows(n)[0] == [("imp", None), ("exp", None)]
    cons, _ = S.class_b_scan(n)
    assert set(cons[0]["meta"]) == {
        "name",
        "q",
        "basis",
        "mttr_hours",
        "in_metric_scope",
    }


def _with_series(n):
    n.links_t.p_max_pu = pd.DataFrame(
        {"imp": [1.0, 0.5], "exp": [0.7, 0.9]}, index=n.snapshots
    )
    n.links_t.p_min_pu = pd.DataFrame({"exp": [0.0, 0.1]}, index=n.snapshots)
    return n


def test_the_network_after_the_outage_is_the_one_before():
    n = _with_series(_site())
    before = n.copy()
    [c] = S.class_b_scan(n)[0]
    assert _closed(n, c) == ["imp", "exp"]
    pd.testing.assert_frame_equal(n.links, before.links)
    for attr in ("p_max_pu", "p_min_pu"):
        pd.testing.assert_frame_equal(n.links_t[attr], before.links_t[attr])


def test_an_error_between_the_two_links_leaves_nothing_closed():
    n = _with_series(_site())
    before = n.copy()
    with pytest.raises(KeyError):
        S._close_links(n, ("imp", "exp", "gone"))

    class Stop(Exception):
        pass

    class Trap(pd.DataFrame):
        def __setitem__(self, key, value):
            if key == "exp" and isinstance(value, float):
                raise Stop
            super().__setitem__(key, value)

    n.links_t["p_max_pu"] = Trap(n.links_t.p_max_pu)
    with pytest.raises(Stop):
        S._close_links(n, ("imp", "exp"))
    pd.testing.assert_frame_equal(n.links, before.links)
    for attr in ("p_max_pu", "p_min_pu"):
        pd.testing.assert_frame_equal(
            pd.DataFrame(n.links_t[attr]), before.links_t[attr]
        )


def test_a_pair_counts_once_towards_the_link_budget(monkeypatch):
    monkeypatch.setattr(S, "MAX_CLASS_B_LINKS", 1)
    assert len(S.class_b_contingencies(_site(exp=(0.002, 12.0)))) == 1
    with pytest.raises(S.SweepBudgetError):
        S.class_b_contingencies(_site(exp=(0.01, 20.0)))


def test_the_ranking_prices_the_pair_once_and_names_the_other_link():
    n = _site(exp=(0.002, 12.0))
    PyPSAService.set_network(n)
    rows, _ = S.run_class_b_sweep(
        n,
        PyPSAService.get_lock(),
        SolverConfig(voll=3000.0),
        log_queue=queue.SimpleQueue(),
    )
    [row] = rows
    mode = row["failure_mode"]
    assert (mode["name"], mode["also_out"]) == ("imp", ["exp"])
    assert "connection_note" not in mode
    # 10 MW short of the 40 MW load once the wind is alone: 10 x 8,760 h.
    assert mode["full_outage_eue_mwh"] == pytest.approx(10.0 * 8760.0, rel=1e-3)


def test_lost_production_follows_the_import_when_the_data_sit_on_the_export(
    monkeypatch,
):
    from services.adequacy import process_loss
    from services.solver import process_uc

    asked = []
    monkeypatch.setattr(
        process_uc, "process_mask", lambda links: pd.Series(True, links.index)
    )
    monkeypatch.setattr(
        process_loss,
        "expected_outage_loss",
        lambda n, link, mttr, q: asked.append(link) or {},
    )
    n = _site(imp=None, exp=(0.01, 20.0))
    meta = S.class_b_scan(n)[0][0]["meta"]
    S._process_loss_rows(n, [{"failure_mode": {}, "meta": meta}], restored=True)
    assert asked == ["imp"]


def test_the_workbook_row_says_what_fails_with_it():
    from services.results_workbook.views_adequacy import _fmea_row

    row = {"name": "imp", "failure_class": "B"}
    assert _fmea_row(row)["note"] == _fmea_row({**row, "note": None})["note"]
    pair = _fmea_row({**row, "also_out": ["exp"], "connection_note": "Same."})
    assert pair["note"] == "Fails together with exp. Same."


@pytest.mark.parametrize(
    "imp, exp, missing",
    [
        ((0.002, 12.0), None, []),
        (None, (0.002, 12.0), []),
        (None, None, ["imp"]),
        (None, (0.002, NAN), ["imp"]),
    ],
)
def test_the_missing_data_list_asks_once_per_connection(imp, exp, missing):
    from services.adequacy.eh_readiness import outage_scan

    _count, rows, _refused = outage_scan(_site(imp, exp), ["imp"])
    assert [r["name"] for r in rows if r["class"] == "Link"] == missing


def test_the_monte_carlo_refuses_the_hybrid_plant():
    # The simulation would draw the two Links apart. It never does today: the
    # grid cannot be separated from a site that also exports. Once it can, the
    # pair has to be one draw (.scratch/template-outage-data/issues/04).
    from project_templates.eh_templates import BUILDERS, TEMPLATE_META
    from services.adequacy.archetypes import HubBoundaryError, hub_boundary_copy
    from services.adequacy.eh_study_runner import _PACK_FACTORY

    pack = _PACK_FACTORY[TEMPLATE_META["eh_ipp_hybrid"]["recommended_archetype"]]()
    n = BUILDERS["eh_ipp_hybrid"]()
    assert S.connection_pairs(n) == ({"grid_import": "grid_export"}, {})
    with pytest.raises(HubBoundaryError, match="does not separate the hub"):
        hub_boundary_copy(n, pack)
    assert math.isnan(n.links.at["grid_export", "outage_rate_value"])
