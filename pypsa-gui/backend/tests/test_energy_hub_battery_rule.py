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
    assert "met by only one of the two results" in finding["title"]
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
    from services.adequacy.grid_connection import MARGIN_NOTE

    n = _hub(True)
    assert battery_note_field(n, MARGIN_NOTE) == {"battery_note": MARGIN_NOTE}
    n.remove("StorageUnit", "bess")
    assert battery_note_field(n, MARGIN_NOTE) == {}
    islanded = _hub(True)
    islanded.links["p_nom"] = 0.0
    assert battery_note_field(islanded, MARGIN_NOTE) == {}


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


def test_the_simulations_goal_reads_both_results_in_each_period():
    from services.adequacy.lole_verdict import plan_verdict
    from tests.test_staged_goal import _stage

    def run(late, other, unknown=True):
        rows = lambda x: {"2030": _stage(5, 0.0), "2035": _stage(10, x)}  # noqa: E731
        whole = lambda r: {k: r["2035"][k] for k in ("lole_hours", "lole_ci")}  # noqa: E731
        beside = {"id": "battery_help", **whole(rows(other)), "by_period": rows(other)}
        m = {**whole(rows(late)), "by_period": rows(late), "n_samples": 400, "batteries": {
            "connection_unknown": [{"cause": "no_link"}] if unknown else [], "beside": beside}}  # fmt: skip
        return plan_verdict(m, 15 * 3.0, 2000, both=True)

    # 3.6 and 2.4 h/yr in 2035 are 36 and 24 h, both under the 45 h of the whole horizon.
    out = run(3.6, 2.4)
    assert out["verdict"] == "not_confident" and out["worst_stage"]["period"] == "2035"
    assert "only one of the two results" in out["settle_reason"]
    assert run(3.6, 3.2)["verdict"] == "miss" and run(2.0, 1.0)["verdict"] == "pass"
    assert run(3.6, 2.4, unknown=False)["verdict"] == "miss"


def test_several_batteries_with_a_control_get_a_reason_and_no_hours():
    """E4-60: the hours would depend on which battery is the fullest."""
    n = _hub(link_data=True, relief_control="automatic", relief_protects='["grid_import"]', relief_response_s=1.0,
             relief_failure_on_demand=0.01, relief_source="site test")  # fmt: skip
    n.add("StorageUnit", "second", bus="site", carrier="battery", p_nom=5.0, max_hours=2.0)  # fmt: skip
    report, cert = _certificate(n, 350.0)
    section = report.sections["certification"]
    assert section.status == "not_established"
    assert section.note.startswith(
        "Not decided: this site has more than one battery, and at least one (“bess”)"
    )
    assert "mc_lole_h" not in (cert or {}) and "verdict" not in (cert or {})
