# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""BATTERY-RELIEF-2 through the energy-hub study: the certificate, its figure beside, the review and the report.

The hub: 60 MW of load, a 62 MW genset (5 %, 8 h) and a 60 MW battery of 8 h behind one 80 MW connection.
"""

import queue
import threading

import pandas as pd
import pypsa
import pytest

from models.energy_hub import (
    AvailabilityTarget,
    default_strong_grid_pack,
    default_weak_flexible_pack,
)
from services.adequacy import eh_study as S
from services.adequacy.eh_review import review_report
from services.reports.evidence import _t_certification
from services.solver_service import SolverConfig

HOURS = 336


def _hub(link_data: bool, link_mw=80.0, **bess):
    n = pypsa.Network(snapshots=pd.date_range("2030-01-01", periods=HOURS, freq="h"))
    n.snapshot_weightings.loc[:, :] = 8760.0 / HOURS
    n.add("Carrier", ["gas", "AC", "battery"])
    n.add("Bus", ["grid", "site"], carrier="AC")
    n.add(
        "Generator",
        "supply",
        bus="grid",
        carrier="AC",
        p_nom=500.0,
        marginal_cost=100.0,
    )
    n.add("Load", "load", bus="site", p_set=60.0)
    data = {"outage_rate_basis": "FOR", "mttr_hours": 8.0}
    n.add("Generator", "genset", bus="site", carrier="gas", p_nom=62.0, marginal_cost=10.0,
          outage_rate_value=0.05, **data)  # fmt: skip
    n.add("Link", "grid_import", bus0="grid", bus1="site", carrier="AC", p_nom=link_mw, eh_role="grid_import",
          outage_rate_value=0.05 if link_data else float("nan"), **(data if link_data else {}))  # fmt: skip
    n.add(
        "StorageUnit",
        "bess",
        bus="site",
        carrier="battery",
        p_nom=65.0,
        max_hours=8.0,
        **bess,
    )
    return n


def _certificate(n, goal, base=None, **overlay):
    from services.pypsa_service import PyPSAService

    base = base or default_strong_grid_pack()
    pack = base.model_copy(update={
        "availability": AvailabilityTarget(ens_cap_permyriad=2000.0, target_lole_h=goal, certification_metric="mc_lole"),
        "levers": base.levers.model_copy(update={"storage_duration": False}), "mc_draws": 400,
        "mc_cov_target": 10.0,  # one batch: two studies then share their draws
    })  # fmt: skip
    if overlay:
        pack = pack.model_copy(
            update={"import_overlay": pack.import_overlay.model_copy(update=overlay)}
        )
    PyPSAService.set_network(n)
    report = S.run_eh_study(
        n, pack, SolverConfig(voll=150.0), lock=PyPSAService.get_lock(), stop_event=threading.Event(),
        log_queue=queue.SimpleQueue(), stages=("apply_pack", "ens_solve", "mc_certify", "assemble"),
    )  # fmt: skip
    return report, report.sections["certification"].payload


@pytest.fixture(scope="module")
def unknown():
    return _certificate(_hub(link_data=False), 350.0)


def test_an_import_link_without_data_leaves_the_goal_undecided(unknown):
    _report, cert = unknown
    batteries = cert["batteries"]
    assert batteries["connection_unknown"] == [
        {"cause": "no_outage_data", "names": ["grid_import"], "beside": None}
    ]
    beside = batteries["beside"]
    assert (
        beside["id"] == "battery_help"
        and beside["lole_h_per_year"] < 350.0 < cert["mc_lole_h"]
    )
    assert (
        cert["lole_ci"][0] <= beside["lole_ci"][0] and cert["verdict"] == "inconclusive"
    )
    assert cert["undecided_by_battery"] is True and cert["met_on_mean"] is None


def test_the_review_asks_for_the_data_not_for_draws(unknown):
    report, _cert = unknown
    (finding,) = [
        f
        for f in review_report(report.model_dump(mode="json"))["findings"]
        if f["id"] == "certification_inconclusive"
    ]
    assert "only one of the two results" in finding["title"]
    summary = review_report(report.model_dump(mode="json"))["summary"]
    assert summary["undecided_by_battery"] is True
    assert (
        "Enter the outage data of “grid_import”: it has none."
        in finding["recommendation"]
        and not finding["actions"]
    )


def test_the_report_says_how_the_batteries_count(unknown):
    _report, cert = unknown
    rows = {r[0]: r[1] for r in _t_certification(cert).rows}
    assert (
        "can't tell which connection limits this site"
        in rows["Batteries after a failure"]
    )
    assert any(k.endswith("with the batteries' help") for k in rows)
    assert not any(
        "atter" in r[0]
        for r in _t_certification(
            {k: v for k, v in cert.items() if k != "batteries"}
        ).rows
    )


def test_both_results_over_the_goal_still_fail_it():
    _report, cert = _certificate(_hub(link_data=False), 1e-3 + 8760.0 / HOURS / 400)
    assert cert["verdict"] == "fail" and "undecided_by_battery" not in cert


def test_a_stated_control_counts_and_the_figure_beside_is_without_it():
    # The connection carries 30 of the 60 MW, so the site needs the genset or the battery beside it.
    control = {"relief_control": "automatic", "relief_protects": '["grid_import"]', "relief_response_s": 1.0,
               "relief_failure_on_demand": 0.0}  # fmt: skip
    _r, held = _certificate(_hub(True, 30.0), 3.0)
    _r, cert = _certificate(_hub(True, 30.0, **control), 3.0)
    assert held["batteries"]["uses"][0]["code"] == "no_control_stated"
    assert cert["batteries"]["uses"][0]["use"] == "controlled"
    assert (
        cert["mc_lole_h"]
        == held["batteries"]["beside"]["lole_h_per_year"]
        < held["mc_lole_h"]
    )
    assert cert["batteries"]["beside"]["id"] == "without_control"
    assert cert["batteries"]["beside"]["lole_h_per_year"] == held["mc_lole_h"]


def test_the_readers_carry_the_treatment(unknown):
    from routers.compare import _battery_notes

    report, cert = unknown
    wire = report.model_dump(mode="json")
    assert (
        review_report(wire)["summary"]["batteries"]["notes"]
        == cert["batteries"]["notes"]
    )
    assert _battery_notes(wire) == cert["batteries"]["notes"] != []
    assert _battery_notes({}) == []


def test_results_that_keep_the_batteries_help_say_so():
    from services.adequacy.engine_revision import battery_note_field
    from services.adequacy.grid_connection import SWEEP_NOTE

    n = _hub(True)
    assert battery_note_field(n, SWEEP_NOTE) == {"battery_note": SWEEP_NOTE}
    n.remove("StorageUnit", "bess")
    assert battery_note_field(n, SWEEP_NOTE) == {}
    islanded = _hub(True)
    islanded.links["p_nom"] = 0.0
    assert battery_note_field(islanded, SWEEP_NOTE) == {}


def test_a_ups_alone_gets_no_sentence_on_the_grid_area():
    from services.adequacy.mc_zonal import _a_battery_counts

    ups, held = (
        {"battery": "ups", "use": "not_counted"},
        {"battery": "bess", "use": "held"},
    )
    assert not _a_battery_counts(
        {"batteries": {"uses": [ups]}}
    ) and not _a_battery_counts({})
    assert _a_battery_counts({"batteries": {"uses": [ups, held]}})


def test_a_connection_with_a_yearly_energy_limit_is_named_as_left_out_not_as_without_data():
    _report, cert = _certificate(
        _hub(link_data=True),
        100.0,
        default_weak_flexible_pack(),
        import_p_nom_mw=80.0,
        import_energy_mwh_per_year=300000.0,
    )
    assert [c["cause"] for c in cert["batteries"]["connection_unknown"]] == ["left_out"]
    assert (
        "The study can't count “grid_import” as a grid connection, because its yearly energy is limited."
        in cert["batteries"]["notes"]
    )


@pytest.mark.parametrize("damaged", [
    None, "text", [], {"sections": "text"}, {"sections": []}, {"sections": {"certification": 3}},
    {"sections": {"certification": {"payload": []}}},
    {"sections": {"certification": {"payload": {"batteries": "x"}}}},
    *({"sections": {"certification": {"payload": {"batteries": {"notes": x}}}}} for x in (3, "text", {}, ["a", 1])),
])  # fmt: skip
def test_a_damaged_report_gives_the_comparison_no_notes(damaged):
    from routers.compare import _battery_notes

    assert _battery_notes(damaged) == []


@pytest.mark.parametrize("damaged", [
    None, 3, "text", [], [3], {}, *({"notes": x} for x in (None, 3, [3], "text", {}, ["a", 1]))])  # fmt: skip
def test_a_damaged_record_leaves_its_notes_out_of_the_report_and_the_review(damaged):
    cert = {"verdict": "inconclusive", "undecided_by_battery": True, "batteries": damaged}  # fmt: skip
    rows = dict(_t_certification(cert).rows)
    assert "Batteries after a failure" not in rows
    review = review_report({"sections": {"certification": {"payload": cert}}})
    (found,) = [f for f in review["findings"] if f["id"] == "certification_inconclusive"]  # fmt: skip
    assert found["recommendation"] == "Not a failure."


@pytest.mark.parametrize(
    "beside", [{}, {"id": "no"}, {"id": []}, {"id": None}, [], "text", 3]
)
def test_a_damaged_second_figure_is_left_out_and_the_notes_stay(beside):
    batteries = {"notes": ["“bess” is held."], "beside": beside}
    rows = dict(_t_certification({"batteries": batteries}).rows)
    assert rows["Batteries after a failure"] == "“bess” is held."
    assert not [k for k in rows if "the control" in k or "batteries' help" in k]


# ── owed from the second pass on #3126 ──────────────────────────────────────


def test_an_area_holds_every_link_of_its_own_and_names_the_ones_without_data():
    from tests.test_energy_hub_zonal_areas import _freeze, two_grid_hub

    n = two_grid_hub(a2=True)
    z = _freeze(n).zonal_inputs
    names = [u.name for u in z.hub.units]
    assert [{names[i] for i in a.import_idx} for a in z.areas] == [
        {"link:poc_a", "link:poc_a2"},
        {"link:poc_b"},
    ]
    assert [tuple(x for x, _mw in a.firm_links) for a in z.areas] == [(), ()]
    n = two_grid_hub(a2=True)
    n.links.loc["poc_a2", ["outage_rate_value", "mttr_hours"]] = float("nan")
    z = _freeze(n).zonal_inputs
    names = [u.name for u in z.hub.units]
    assert [names[i] for i in z.areas[0].import_idx] == ["link:poc_a"]
    assert [tuple(x for x, _mw in a.firm_links) for a in z.areas] == [("poc_a2",), ()]


def test_the_figure_beside_holds_the_critical_feeder_too():
    # The site's critical bus hangs on one feeder that is out 2 % of the year, whatever the battery does.
    n = _hub(True, 30.0)
    n.add("Bus", "hall", carrier="AC")
    n.add("Load", "it", bus="hall", p_set=1.0)
    n.add("Link", "feeder", bus0="site", bus1="hall", carrier="AC", p_nom=5.0, outage_rate_value=0.02,
          outage_rate_basis="FOR", mttr_hours=8.0)  # fmt: skip
    n.buses["eh_critical"] = n.buses.index == "hall"
    _r, cert = _certificate(n, 3.0)
    own = 0.02 * 8760.0
    beside = cert["batteries"]["beside"]
    assert beside["id"] == "battery_help"
    assert own * 0.99 < beside["lole_h_per_year"] < cert["mc_lole_h"]


def test_the_simulations_goal_names_the_second_figure():
    from services.adequacy.mc_loop_runner import _goal_block
    from tests.test_adequacy_grid_connection import _decided, _hidden

    goal = {"value": 2.0, "source": "project"}
    run = _decided(_hidden(3.0, [2.8, 3.2], 1.0, [0.9, 1.1]), 2.0)
    out = _goal_block(run, goal, 2.0)
    assert out["verdict"] == "not_confident"
    assert "only one of the two results" in out["settle_reason"]
    assert out["settle_draws"] is None
    assert out["undecided_by_battery"] is True
    run = _decided(_hidden(3.0, [2.8, 3.2], 2.9, [2.7, 3.1]), 2.0)
    plain = _goal_block(run, goal, 2.0)
    assert plain["verdict"] == "miss" and "undecided_by_battery" not in plain


def test_a_finished_loop_says_how_the_plan_it_shows_counts_its_batteries():
    from services.adequacy.coupling import _mc_block
    from services.adequacy.grid_connection import plan_batteries_field

    def row(batteries):
        m = (
            {"lole_hours": 1.0, "batteries": batteries}
            if batteries
            else {"lole_hours": 1.0}
        )
        return {"mc": _mc_block(m)}

    start, built = {"notes": ["start"]}, {"notes": ["built"]}
    assert plan_batteries_field({}, None, row(built)) == {"batteries": built}
    assert plan_batteries_field({"batteries": start}, row(built), row(start)) == {
        "batteries": built
    }
    # The plan it shows has none left, and a loop without any plan keeps what it said at the start.
    assert plan_batteries_field({"batteries": start}, None, row(None)) == {
        "batteries": None
    }
    assert plan_batteries_field({"batteries": start}, None, None) == {}
    assert plan_batteries_field({}, None, row(None)) == {}


@pytest.mark.parametrize("use, said", [("held", True), ("connection_unknown", True), ("controlled", False), ("off_grid", False)])  # fmt: skip
def test_the_studys_failure_rows_say_that_the_batteries_help_in_every_outage(use, said):
    from services.adequacy.grid_connection import SWEEP_NOTE, helped_everywhere_field

    out = helped_everywhere_field({"uses": [{"battery": "b", "use": use}]})
    assert out == ({"battery_note": SWEEP_NOTE} if said else {})
    assert (
        helped_everywhere_field(None) == helped_everywhere_field({"uses": None}) == {}
    )


@pytest.mark.parametrize("uses", [5, True, float("nan"), "held", {"use": "held"}, [["held"]], [None, 3]])  # fmt: skip
def test_a_damaged_record_of_the_batteries_adds_no_note_to_the_failure_rows(uses):
    from services.adequacy.grid_connection import helped_everywhere_field

    assert helped_everywhere_field({"uses": uses}) == {}


# ── each period of a staged plan (E4-11) against both results ───────────────


def _staged_hub(**bess):
    """The hub over 2030 (5 years, no load yet) and 2035 (10 years, 60 MW): the battery matters in 2035 alone."""
    from tests.test_energy_hub_critical_feeder import _staged

    n = _staged(_hub(link_data=False, **bess))
    n.loads_t.p_set = pd.DataFrame(
        {"load": [0.0] * HOURS + [60.0] * HOURS}, index=n.snapshots
    )
    return n


def test_a_period_that_only_one_result_carries_leaves_the_plan_undecided():
    _r, cert = _certificate(_staged_hub(), 350.0)
    early, late = cert["stages"]
    rows = cert["batteries"]["beside"]["by_period"]
    beside = {str(period): row for period, row in rows.items()}[late["period"]]
    assert early["verdict"] == "pass"
    assert beside["lole_hours"] / late["years"] < 350.0 < late["lole_h_per_year"]
    assert cert["verdict"] == "inconclusive" == late["verdict"]
    assert cert["worst_stage"]["period"] == late["period"]
    assert cert["undecided_by_battery"] is True and cert["met_on_mean"] is None
    # The average over both periods alone would have reached the goal either way.
    assert cert["mc_lole_h"] < 350.0


def test_a_period_both_results_miss_fails_the_plan():
    _r, cert = _certificate(_staged_hub(), 100.0)
    assert cert["verdict"] == "fail" and "undecided_by_battery" not in cert
    assert cert["met_on_mean"] is False


def test_the_goal_reads_both_results_in_each_period():
    from services.adequacy.enough_draws import _of_both

    def one(early, late):
        rows = [{"period": p, "years": y, "lole_h_per_year": h, "lole_ci_h_per_year": [h, None if w == "miss" else h],
                 "verdict": w} for p, y, (h, w) in (("2030", 5.0, early), ("2035", 10.0, late))]  # fmt: skip
        word = "miss" if "miss" in (early[1], late[1]) else "pass"
        return {"lole_hours": 5 * early[0] + 10 * late[0], "goal": {
            "verdict": word, "range_h": [0.0, None if word == "miss" else 1.0], "settle_draws": None,
            "stages": rows, "worst_stage": rows[1 if late[1] == word else 0]}}  # fmt: skip

    ok, bad = (1.0, "pass"), (4.0, "miss")
    out = _of_both(one(ok, bad), one(ok, ok))
    assert [s["verdict"] for s in out["stages"]] == ["pass", "not_confident"]
    assert out["verdict"] == "not_confident" and out["worst_stage"]["period"] == "2035"
    assert "only one of the two results" in out["settle_reason"]
    assert out["stages"][1]["lole_ci_h_per_year"] == [1.0, None]
    both = _of_both(one(ok, bad), one(ok, (3.5, "miss")))
    assert both["verdict"] == "miss" and both["worst_stage"]["lole_h_per_year"] == 4.0
    assert _of_both(one(ok, ok), one(ok, ok))["verdict"] == "pass"
    # Each result misses it in another period: missed either way.
    apart = _of_both(one(bad, ok), one(ok, bad))
    assert apart["verdict"] == "miss" and apart["worst_stage"]["verdict"] == "miss"
    # GK A2 on #3126: a period is compared with its own second result; that of the whole horizon would read as a miss.
    own = _of_both(one((2.8, "pass"), (3.6, "miss")), one((2.0, "pass"), (2.4, "pass")))
    assert own["verdict"] == "not_confident" and own["worst_stage"]["period"] == "2035"
    assert [s["verdict"] for s in own["stages"]] == ["pass", "not_confident"]


@pytest.mark.parametrize("control, order", [
    (dict(relief_control="automatic", relief_protects='["grid_import"]', relief_response_s=1.0,
          relief_failure_on_demand=0.01, relief_source="site test"), "with the order in which the batteries are used here"),
    ({}, "with the fullest battery used first"),
])  # fmt: skip
def test_a_missed_goal_names_the_order_the_batteries_are_used_in(control, order):
    """E4-60: with a control, the fullest does not always go first; the note on the order says which one does."""
    n = _hub(link_data=True, **control)
    n.add("StorageUnit", "second", bus="site", carrier="battery", p_nom=5.0, max_hours=2.0)  # fmt: skip
    report, cert = _certificate(n, 0.01)
    assert cert["verdict"] == "fail"
    said = f"{order}; another order can give fewer hours short"
    assert cert["store_order"] == said
    assert f"missed {said}" in report.sections["certification"].note


@pytest.mark.parametrize("peak", [False, True])
def test_where_a_battery_without_a_control_runs_empty_too_early_a_reason_and_no_hours(
    peak,
):
    """E4-60: "second" goes first. With the peak it is empty after two hours of 5 MW above the 142 MW of the link and
    the genset; the third hour needs 70 MW, and "bess" has 65."""
    n = _hub(link_data=True, relief_control="automatic", relief_protects='["grid_import"]', relief_response_s=1.0,
             relief_failure_on_demand=0.01, relief_source="site test")  # fmt: skip
    n.add("StorageUnit", "second", bus="site", carrier="battery", p_nom=5.0, max_hours=2.0)  # fmt: skip
    if peak:
        n.loads_t.p_set["load"] = [147.0, 147.0, 212.0] + [60.0] * (HOURS - 3)
    report, cert = _certificate(n, 350.0)
    section = report.sections["certification"]
    if not peak:
        assert section.status == "ok" and cert["mc_lole_h"] > 0.0
        return
    assert section.status == "not_established"
    assert section.note.startswith(
        "Reliability goal not decided: only some batteries of this site react to a failure by themselves (“bess”)."
    )
    assert "mc_lole_h" not in (cert or {}) and "verdict" not in (cert or {})


def test_a_goal_that_only_a_full_start_reaches_is_not_decided(monkeypatch):
    """With one repeat of two weeks before it, the battery's level at the start still counts: about 1,680 h from
    empty and 1,545 h from full. More draws would not tell which is right, so nothing asks for them."""
    from services.adequacy import run_up

    monkeypatch.setattr(run_up, "STEPS_MAX", 1)
    n = _hub(link_data=True, link_mw=62.0)
    n.storage_units["max_hours"] = 48.0
    n.links["mttr_hours"], n.links["outage_rate_value"] = 300.0, 0.2
    n.generators.loc["genset", "p_nom"] = 1.0
    report, cert = _certificate(n, 1600.0)
    why = (
        "with empty storage at the start the goal is missed, with full storage it is "
        "met, and the simulation is too short to tell which is right"
    )
    assert cert["verdict"] == "inconclusive" and cert["met_on_mean"] is None
    assert cert["undecided_by_start"] == why
    assert (
        report.sections["certification"].note
        == cert["undecided"]
        == f"Reliability goal not decided: {why}."
    )
    out = review_report(report.model_dump(mode="json"))
    assert out["summary"]["undecided_by_start"] == why
    [found] = [f for f in out["findings"] if f["id"] == "certification_inconclusive"]
    assert why in str(found)
    assert "more draws" not in str(found)
    [note] = [x for x in cert["clock"]["notes"] if "ran twice" in x]
    assert "after 1 repeat of" in note and "link:" not in note
    # 1,200 h are out of reach from either start, and that is the lower end's word too.
    _report, cert = _certificate(n, 1200.0)
    assert cert["verdict"] == "fail" and "undecided_by_start" not in cert
