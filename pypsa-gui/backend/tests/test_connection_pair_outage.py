# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""OUTAGE-DATA-4: a grid connection metered by two Links fails as one.

An import Link and a Link with its buses reversed are one connection when the
project says so, or when it does not say and both are one-way and alone between
their buses. The class-B ranking takes both out in one contingency; every other
layout keeps one contingency per Link.
"""

from __future__ import annotations

import math
import queue

import pandas as pd
import pypsa
import pytest

from services.adequacy import connection as C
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


def _state_connection(n, imp="A", exp="A"):
    n.links["physical_connection"] = None
    n.links["physical_connection"] = n.links["physical_connection"].astype(object)
    n.links.at["imp", "physical_connection"] = imp
    n.links.at["exp", "physical_connection"] = exp
    return n


BOTH = "imp and exp (taken as one connection)"
UNSAID = (
    "The project does not say whether imp and exp are one connection. "
    "The ranking takes them as one."
)


def _rows(n):
    cons, refused = S.class_b_scan(n)
    return [(c["meta"]["name"], C.mode_name(c["meta"])) for c in cons], refused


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
    assert _rows(n) == ([("imp", BOTH)], [])
    assert cons[0]["id"] == "link:imp:forced_outage"
    assert cons[0]["meta"]["connection"] == {"links": ["imp", "exp"], "stated": False}
    assert cons[0]["meta"]["connection_notes"] == [UNSAID]
    assert _closed(n, cons[0]) == ["imp", "exp"]


def test_the_same_data_on_both_links_is_still_one_failure():
    assert _rows(_site(exp=(0.002, 12.0)))[0] == [("imp", BOTH)]


def test_data_on_the_export_link_alone_closes_the_import_too():
    n = _site(imp=None, exp=(0.01, 20.0))
    cons, _ = S.class_b_scan(n)
    assert _rows(n)[0] == [("exp", BOTH)]
    assert cons[0]["meta"]["q"] == 0.01
    assert _closed(n, cons[0]) == ["imp", "exp"]


def test_a_refused_import_basis_is_named_and_the_export_data_serve_the_pair():
    rows, refused = _rows(_site(exp=(0.002, 12.0), import_basis="EAF"))
    assert rows == [("exp", BOTH)]
    assert [r["name"] for r in refused] == ["imp"]
    # The refused data are no second data set of the connection.
    [c] = S.class_b_scan(_site(exp=(0.002, 12.0), import_basis="EAF"))[0]
    assert C.data_of_text(c["meta"]) == ""


def test_the_data_of_a_link_not_in_service_do_not_speak_for_the_pair():
    n = _site(exp=(0.002, 12.0))
    n.links.at["imp", "p_nom"] = 0.0
    assert _rows(n)[0] == [("exp", BOTH)]


def test_two_links_without_a_repair_time_have_the_same_data():
    assert _rows(_site(imp=(0.002, NAN), exp=(0.002, NAN)))[0] == [("imp", BOTH)]


def test_different_data_keep_two_rows_that_say_they_are_one_connection():
    n = _state_connection(_site(exp=(0.01, 20.0)))
    cons, _ = S.class_b_scan(n)
    said = "imp and exp (one connection)"
    assert _rows(n)[0] == [("imp", said), ("exp", said)]
    for c in cons:
        assert _closed(n, c) == ["imp", "exp"]
        assert (
            C.data_of_text(c["meta"]) == f"with the outage data of {c['meta']['name']}"
        )
    assert C.notes_of([c["meta"] for c in cons]) == [
        "imp and exp are one connection, but their outage data differ. Each row takes "
        "both links out, so do not add the two rows up. Enter the same outage data for "
        "both links to get one row."
    ]


def test_the_project_says_which_links_are_one_connection():
    n = _state_connection(_site())
    assert _rows(n)[0] == [("imp", "imp and exp (one connection)")]
    assert "connection_notes" not in S.class_b_scan(n)[0][0]["meta"]
    # Stated beats the layout: a two-way export, and a circuit beside them.
    n.links.at["exp", "p_min_pu"] = -1.0
    n.add("Link", "circuit2", bus0="grid", bus1="site", p_nom=100.0)
    n.links.at["circuit2", "physical_connection"] = "B"
    assert C.connections(n)[0]["exp"] == C.Connection(("imp", "exp"), stated=True)
    # Two texts are two connections, and nothing is left to say about it.
    assert C.connections(_state_connection(_site(), exp="B")) == ({}, {})


def test_no_answer_is_the_same_with_and_without_the_column():
    plain = C.connections(_site())
    assert plain[0]["exp"] == C.Connection(("imp", "exp"), stated=False)
    for blank in (None, "", " ", float("nan")):
        assert C.connections(_state_connection(_site(), blank, blank)) == plain
    # An answer for one link alone is none either; the row names the other.
    n = _state_connection(_site(), exp=None)
    [c] = S.class_b_scan(n)[0]
    assert c["meta"]["connection"] == {"links": ["imp", "exp"], "stated": False}
    assert c["meta"]["connection_notes"] == [
        "The project does not say whether imp and exp are one connection: exp has no "
        "“Physical connection”. The ranking takes them as one."
    ]
    n.links.at["exp", "p_min_pu"] = -1.0
    assert C.connections(n)[0] == {}


def test_a_blank_link_beside_two_connections_joins_neither():
    n = _state_connection(_site(exp=(0.002, 12.0)), exp=None)
    _parallel_import(n)
    n.links.at["imp2", "physical_connection"] = "B"
    found, notes = C.connections(n)
    assert found == {}
    assert "there are more than two links between their buses" in notes["exp"]


def test_a_blank_link_beside_a_stated_connection_is_named():
    said = (
        "The project does not say whether {} belongs to the same connection as {}: {} has "
        "no “Physical connection”. The ranking does not take it out with them."
    )
    n = _state_connection(_site(), imp=None)
    _parallel_export(n)
    n.links.at["exp2", "physical_connection"] = "A"
    found, notes = C.connections(n)
    assert found["exp"].links == ("exp", "exp2") and "imp" not in found
    assert notes["imp"] == notes["exp"] == said.format("imp", "exp and exp2", "imp")
    n = _state_connection(_site(), exp=None)
    _parallel_import(n)
    n.links.at["imp2", "physical_connection"] = "A"
    [c] = S.class_b_scan(n)[0]
    assert _closed(n, c) == ["imp", "imp2"]
    assert c["meta"]["connection_notes"] == [said.format("exp", "imp and imp2", "exp")]


def test_a_blank_link_beside_a_stated_connection_without_an_import_says_nothing():
    n = _state_connection(_site(), exp=None)
    _parallel_import(n)
    n.links.at["imp2", "physical_connection"] = "A"
    n.links["eh_role"] = ""
    found, notes = C.connections(n)
    assert found["imp"].links == ("imp", "imp2") and notes == {}


def test_every_link_with_the_same_text_goes_out_together():
    n = _state_connection(_site(exp=(0.01, 20.0)))
    _parallel_export(n)
    n.links.at["exp2", "physical_connection"] = " A "
    n.links.loc["exp2", ["outage_rate_value", "mttr_hours"]] = (0.01, 20.0)
    n.links.at["exp2", "outage_rate_basis"] = "FOR"
    cons, _ = S.class_b_scan(n)
    said = "imp, exp and exp2 (one connection)"
    assert _rows(n)[0] == [("imp", said), ("exp", said)]  # one row per data set
    assert all(_closed(n, c) == ["imp", "exp", "exp2"] for c in cons)
    [note] = C.notes_of([c["meta"] for c in cons])
    assert "takes all these links out" in note
    # Upper and lower case are two texts, as on the campus drawing.
    n.links.at["exp2", "physical_connection"] = "a"
    assert C.connections(n)[0]["imp"].links == ("imp", "exp")


def test_one_text_on_links_that_do_not_meet_is_named_not_joined():
    n = _state_connection(_site())
    n.add("Bus", "town_bus", carrier="AC")
    n.links.at["exp", "bus1"] = "town_bus"
    found, notes = C.connections(n)
    assert found == {}
    assert "do not join the same two buses" in notes["imp"] == notes["exp"]


def test_a_sum_counts_a_connection_once():
    pair = {"connection": {"links": ["imp", "exp"], "stated": True}}
    rows = [{**pair, "v": 1.0}, {"name": "tie", "v": 2.0}, {**pair, "v": 3.0}]
    assert C.once_per_connection(rows, lambda r: r["v"]) == rows[1:]


def _ranking():
    c = {"links": ["imp", "exp"], "stated": True}
    row = {"failure_class": "B", "component_class": "Link", "zero_reason": None}
    return [
        {
            **row,
            "name": x,
            "mode_id": f"link:{x}:forced_outage",
            "criticality_eur_per_year": crit,
            "connection_notes": ["Differ."],
            "connection": {**c, "data_of": x},
        }
        for x, crit in (("imp", 60.0), ("exp", 50.0))
    ] + [{**row, "name": "tie", "mode_id": "tie", "criticality_eur_per_year": 40.0}]


def test_the_review_and_the_report_name_and_count_the_connection_once():
    from services.adequacy.eh_review import review_report
    from services.reports.evidence import _t_fmea_top

    review = review_report(
        {"sections": {"fmea_top": {"payload": {"rows": _ranking()}}}}
    )
    [found] = [f for f in review["findings"] if f["id"] == "fmea_dominant_mode"]
    # 60 of 100, not 60 of 150.
    assert (
        found["title"] == "imp and exp (one connection) carries 60% of ranked Link risk"
    )
    table = _t_fmea_top({"rows": _ranking()})
    assert [r[3] for r in table.rows] == [
        "imp and exp (one connection), with the outage data of imp",
        "imp and exp (one connection), with the outage data of exp",
        "tie",
    ]
    assert table.caption.count("Differ") == 1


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


PARALLEL = "there are more than two links between their buses"


@pytest.mark.parametrize(
    "change, cause",
    [
        (_parallel_import, PARALLEL),
        (_parallel_export, PARALLEL),
        (_untagged_second_circuit, PARALLEL),
        (_export_runs_both_ways, "exp can carry power both ways"),
        (_import_runs_both_ways_in_its_series, "imp can carry power both ways"),
        (_export_runs_both_ways_in_its_series, "exp can carry power both ways"),
    ],
)
def test_any_other_layout_is_not_paired_and_the_row_says_so(change, cause):
    n = _site()
    change(n)
    cons, _ = S.class_b_scan(n)
    row = next(c for c in cons if c["meta"]["name"] == "imp")
    assert "connection" not in row["meta"]
    [note] = row["meta"]["connection_notes"]
    assert note.startswith("imp and exp") or note.startswith("imp, exp and exp2")
    assert f" could not be taken out together, because {cause}. Each row takes" in note
    assert _closed(n, row) == ["imp"]


def test_a_link_to_another_bus_or_without_the_tag_makes_no_pair():
    n = _site()
    n.add("Bus", "town_bus", carrier="AC")
    n.links.at["exp", "bus1"] = "town_bus"
    assert C.connections(n) == ({}, {})
    n = _site(exp=(0.002, 12.0))
    n.links["eh_role"] = ""
    assert _rows(n)[0] == [("imp", "imp"), ("exp", "exp")]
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
    # Also with a row for each data set: it is still one connection.
    n = _site(exp=(0.01, 20.0))
    assert len(S.class_b_contingencies(n)) == 2
    n.add("Link", "tie", bus0="grid", bus1="site", carrier="AC", p_nom=9.0)
    n.links.loc["tie", ["outage_rate_value", "mttr_hours"]] = (0.01, 20.0)
    n.links.at["tie", "outage_rate_basis"] = "FOR"
    with pytest.raises(S.SweepBudgetError):
        S.class_b_contingencies(n)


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
    assert (mode["name"], C.mode_name(mode)) == ("imp", BOTH)
    assert mode["connection_notes"] == [UNSAID]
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
    assert asked == [["imp", "exp"]]
    # A link alone is asked for by its name.
    n.remove("Link", "exp")
    n.links.loc["imp", ["outage_rate_value", "mttr_hours"]] = (0.01, 20.0)
    meta = S.class_b_scan(n)[0][0]["meta"]
    S._process_loss_rows(n, [{"failure_mode": {}, "meta": meta}], restored=True)
    assert asked[1:] == ["imp"]


def test_the_workbook_row_says_what_fails_with_it():
    from services.results_workbook.views_adequacy import _fmea_row

    row = {"name": "imp", "failure_class": "B"}
    assert _fmea_row(row)["note"] == _fmea_row({**row, "note": None})["note"]
    pair = _fmea_row({**row, "note": "n", **_ranking()[0]})
    assert pair["name"] == "imp and exp (one connection)"
    assert pair["note"] == "n; with the outage data of imp"


def test_a_ranking_made_before_reads_out_of_date_where_a_pair_exists():
    size = S.CLASS_B_RULE_SIZE
    assert S.CLASS_B_RULE not in (size, None)
    assert S.class_b_rule_moved(_site(), size) is True
    assert S.class_b_rule_moved(_site()) is True
    assert S.class_b_rule_moved(_site(imp=None), size) is False
    assert S.class_b_rule_moved(_state_connection(_site(), exp="B"), size) is False
    # A link sized by a solve moved the ranking before the size rule only.
    sized = _site()
    sized.remove("Link", "exp")
    sized.links["p_nom_extendable"] = True
    assert S.class_b_rule_moved(sized) is True
    assert S.class_b_rule_moved(sized, size) is False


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
    assert C.connections(n)[0]["grid_import"].links == ("grid_import", "grid_export")
    with pytest.raises(HubBoundaryError, match="does not separate the hub"):
        hub_boundary_copy(n, pack)
    assert math.isnan(n.links.at["grid_export", "outage_rate_value"])


def test_a_network_without_the_tag_column_has_no_import():
    n = _site()
    del n.links["eh_role"]
    assert C.connections(n) == ({}, {})


def test_links_between_other_buses_do_not_count_as_parallel():
    n = _site()
    n.add("Bus", "plant", carrier="AC")
    n.add("Link", "feeder", bus0="site", bus1="plant", p_nom=10.0, eh_role="")
    assert C.connections(n) == C.connections(_site())
    # Nor are they beside a stated connection.
    n = _state_connection(n)
    found, notes = C.connections(n)
    assert set(found) == {"imp", "exp"} and notes == {}


def test_two_imports_that_face_each_other_are_no_connection():
    n = _site()
    n.links["eh_role"] = "grid_import"
    assert C.connections(n) == ({}, {})


def test_the_text_on_the_export_link_alone_names_the_import_link():
    [c] = S.class_b_scan(_state_connection(_site(), imp=None))[0]
    assert c["meta"]["connection"]["links"] == ["imp", "exp"]
    assert ": imp has no “Physical connection”" in c["meta"]["connection_notes"][0]


def test_a_stored_row_whose_connection_names_no_links_is_a_plain_row():
    row = {"name": "imp", "connection": {"stated": True}}
    assert C.mode_name(row) == "imp"
    assert C.once_per_connection([row], lambda r: 1.0) == [row]


def test_of_two_equal_rows_a_sum_keeps_the_first():
    pair = {"connection": {"links": ["imp", "exp"], "stated": True}, "v": 1.0}
    rows = [{**pair, "name": "imp"}, {**pair, "name": "exp"}]
    [kept] = C.once_per_connection(rows, lambda r: r["v"])
    assert kept["name"] == "imp"


def test_the_missing_data_list_names_an_import_without_an_export():
    from services.adequacy.eh_readiness import outage_scan

    n = _site(imp=None)
    n.remove("Link", "exp")
    _count, rows, _refused = outage_scan(n, ["imp"])
    assert [r["name"] for r in rows if r["class"] == "Link"] == ["imp"]


@pytest.mark.parametrize(
    "change", [{"outage_rate_value": NAN}, {"outage_rate_basis": "EAF"}]
)
def test_export_data_that_cannot_be_used_do_not_answer_for_the_import(change):
    from services.adequacy.eh_readiness import outage_scan

    n = _site(imp=None, exp=(0.002, 12.0))
    for col, value in change.items():
        n.links.at["exp", col] = value
    _count, rows, _refused = outage_scan(n, ["imp"])
    assert "imp" in [r["name"] for r in rows if r["class"] == "Link"]


def test_the_review_reads_a_connection_row_without_a_value_as_zero():
    from services.adequacy.eh_review import review_report

    rows = _ranking()
    rows[0]["criticality_eur_per_year"] = None
    review = review_report({"sections": {"fmea_top": {"payload": {"rows": rows}}}})
    [found] = [f for f in review["findings"] if f["id"] == "fmea_dominant_mode"]
    assert found["title"].startswith("imp and exp (one connection) carries 56%")
    review_report({"sections": {"fmea_top": {"payload": {"rows": None}}}})


def test_the_ups_counts_as_the_longest_battery_only_when_there_is_one():
    from project_templates.eh_site import _longest_battery_h

    p = {
        "existing": {
            "battery": {"mw": 2.0, "mwh": 1.0},
            "ups": {"mw": 0.0, "minutes": 60.0},
        },
        "candidates": {"bess": {"enabled": False}},
    }
    assert _longest_battery_h(p) == 0.5
    p["existing"]["ups"]["mw"] = 1.0
    assert _longest_battery_h(p) == 1.0
